
import React, { useState, useEffect, useMemo, useRef } from 'react';
import { 
  Dna, Search, Activity, Layers, Zap, Database, ChevronRight, 
  CheckCircle2, Loader2, ExternalLink, Cpu, Microscope, Info, 
  ArrowRight, History, Box, Download, FileText, Share2, Filter,
  X, Server, Code, Terminal, ShieldCheck, Globe, Target, AlertCircle,
  Trash2, Menu
} from 'lucide-react';
import { 
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, 
  ResponsiveContainer, Cell, RadarChart, PolarGrid, 
  PolarAngleAxis, PolarRadiusAxis, Radar 
} from 'recharts';
import { AnalysisStep, DrugCandidate, AnalysisResult } from './types';
import {
  cancelAnalysis,
  csvUrl,
  deleteAnalysisJob,
  getHealth,
  listAnalysisJobs,
  reportUrl,
  runAnalysis,
  type HealthSnapshot,
  type JobSnapshot,
} from './services/apiService';

const HISTORY_STORAGE_KEY = 'ark_history';
const PENDING_DELETIONS_KEY = 'ark_pending_deletions';

const readPendingDeletionIds = (): Set<string> => {
  try {
    const parsed = JSON.parse(localStorage.getItem(PENDING_DELETIONS_KEY) || '[]');
    return new Set(
      Array.isArray(parsed)
        ? parsed.filter((jobId): jobId is string => typeof jobId === 'string')
        : [],
    );
  } catch {
    localStorage.removeItem(PENDING_DELETIONS_KEY);
    return new Set();
  }
};

const writePendingDeletionIds = (jobIds: Set<string>) => {
  try {
    localStorage.setItem(PENDING_DELETIONS_KEY, JSON.stringify([...jobIds].slice(0, 50)));
  } catch {
    // The active session still hides deleted records if browser storage is full.
  }
};

let pendingDeletionSync: Promise<Set<string>> | null = null;

const syncPendingDeletionQueue = (): Promise<Set<string>> => {
  if (pendingDeletionSync) return pendingDeletionSync;

  pendingDeletionSync = (async () => {
    const pending = readPendingDeletionIds();
    for (const jobId of pending) {
      try {
        await deleteAnalysisJob(jobId);
        pending.delete(jobId);
      } catch {
        break;
      }
    }
    writePendingDeletionIds(pending);
    return pending;
  })().finally(() => {
    pendingDeletionSync = null;
  });

  return pendingDeletionSync;
};

const STEP_LABELS: Record<AnalysisStep, string> = {
  [AnalysisStep.IDLE]: '准备就绪',
  [AnalysisStep.TARGET_VALIDATION]: '靶标识别与证据核验',
  [AnalysisStep.STRUCTURE_PREDICTION]: '蛋白结构检索与适用性评估',
  [AnalysisStep.POCKET_ANALYSIS]: '结合口袋识别与几何分析',
  [AnalysisStep.VIRTUAL_SCREENING]: '候选化合物对接评估',
  [AnalysisStep.VISUAL_VALIDATION]: '证据整合与报告生成',
  [AnalysisStep.COMPLETED]: '分析报告已生成'
};

const DATABASES = [
  { name: 'UniProt', color: 'bg-blue-100 text-blue-700', count: '按需检索', type: '靶点与蛋白注释', active: true },
  { name: 'RCSB PDB', color: 'bg-cyan-100 text-cyan-700', count: '按需检索', type: '实验三维结构', active: true },
  { name: 'AlphaFold', color: 'bg-indigo-100 text-indigo-700', count: '按需检索', type: '预测三维结构', active: true },
  { name: 'ChEMBL', color: 'bg-emerald-100 text-emerald-700', count: '按需检索', type: '生物活性数据', active: true },
  { name: 'PubChem', color: 'bg-amber-100 text-amber-700', count: '按需检索', type: '化学物质与理化性质', active: true },
  { name: 'DrugBank', color: 'bg-slate-100 text-slate-600', count: '参考目录', type: '需商业授权，当前未接入', active: false },
  { name: 'ZINC', color: 'bg-slate-100 text-slate-600', count: '参考目录', type: '大规模筛选库，当前未接入', active: false },
  { name: 'TCMSP', color: 'bg-slate-100 text-slate-600', count: '参考目录', type: '中药成分库，当前未接入', active: false }
];

type ModalType = 'none' | 'databases' | 'about';

const formatActivityEvidence = (candidate: DrugCandidate): string => {
  if (candidate.activityEvidence) return candidate.activityEvidence;
  const hasMeasurement =
    candidate.standardValue != null ||
    candidate.pchemblValue != null;
  if (!hasMeasurement) return "未匹配到可解析的 ChEMBL 实验活性记录。";
  const measurement = candidate.standardValue != null
    ? `${candidate.standardValue} ${candidate.standardUnits || ''}`.trim()
    : 'N/A';
  return `ChEMBL ${candidate.standardType || '实验活性'}：${measurement}；pChEMBL ${
    candidate.pchemblValue?.toFixed(2) ?? 'N/A'
  }。`;
};

const formatDockingEvidence = (candidate: DrugCandidate): string =>
  candidate.dockingEvidence ||
  `AutoDock Vina 预测对接评分：${candidate.affinityScore.toFixed(2)} kcal/mol。`;

// --- ProteinViewer Component ---
const ProteinViewer = ({
  pdbId,
  uniprotId,
  customStructureUrl,
}: {
  pdbId?: string;
  uniprotId?: string;
  customStructureUrl?: string;
}) => {
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let isMounted = true;
    const initPlugin = async () => {
      if (!document.getElementById('pdbe-molstar-css')) {
        const link = document.createElement('link');
        link.id = 'pdbe-molstar-css';
        link.rel = 'stylesheet';
        link.href = '/vendor/molstar/pdbe-molstar-light.css';
        document.head.appendChild(link);
      }
      if (!(window as any).PDBeMolstarPlugin) {
        const script = document.createElement('script');
        script.src = '/vendor/molstar/pdbe-molstar-plugin.js';
        script.async = true;
        document.head.appendChild(script);
        await new Promise(resolve => {
          script.onload = resolve;
        });
      }

      if (!isMounted) return;

      if (containerRef.current && (window as any).PDBeMolstarPlugin) {
        containerRef.current.innerHTML = '';
        const plugin = new (window as any).PDBeMolstarPlugin();
        
        const options: any = {
          hideControls: true,
          hideExpandIcon: false,
          hideSettingsIcon: true,
          hideSelectionIcon: true,
          hideAnimationIcon: true,
          hideWatermark: true,
          bgColor: { r: 2, g: 6, b: 23 }, // slate-950
          lighting: 'plastic',
        };

        // Validate structure availability to prevent 404 errors
        let validPdbId = pdbId?.toLowerCase();
        let validUniprotId = uniprotId;
        let afCifUrl = '';
        let esmFoldBlobUrl = '';

        if (customStructureUrl) {
          options.customData = {
            url: new URL(customStructureUrl, window.location.origin).toString(),
            format: 'pdb',
          };
        } else if (validPdbId) {
          try {
            const res = await fetch(`https://data.rcsb.org/rest/v1/core/entry/${validPdbId}`);
            if (!res.ok) {
              await res.text().catch(() => {});
              validPdbId = undefined;
            }
          } catch (e) {
            validPdbId = undefined;
          }
        }

        if (!validPdbId && validUniprotId) {
          try {
            const res = await fetch(`https://alphafold.ebi.ac.uk/api/prediction/${validUniprotId}`, {
              headers: { 'Accept': 'application/json' }
            });
            if (res.ok) {
              const data = await res.json();
              if (data && data.length > 0 && data[0].cifUrl) {
                afCifUrl = data[0].cifUrl;
              } else {
                validUniprotId = undefined;
              }
            } else {
              await res.text().catch(() => {});
              validUniprotId = undefined;
            }
          } catch (e) {
            validUniprotId = undefined;
          }
        }

        // If both failed, try ESMFold prediction
        if (!validPdbId && !afCifUrl && validUniprotId) {
          try {
            // 1. Get sequence from UniProt
            const uniRes = await fetch(`https://rest.uniprot.org/uniprotkb/${validUniprotId}.json`);
            if (uniRes.ok) {
              const uniData = await uniRes.json();
              const sequence = uniData.sequence?.value;
              // ESMFold public API limit is 400 amino acids
              if (sequence && sequence.length <= 400) {
                // 2. Predict structure via ESMFold
                const esmRes = await fetch('https://api.esmatlas.com/foldSequence/v1/pdb/', {
                  method: 'POST',
                  body: sequence
                });
                if (esmRes.ok) {
                  const pdbString = await esmRes.text();
                  const blob = new Blob([pdbString], { type: 'text/plain' });
                  esmFoldBlobUrl = URL.createObjectURL(blob);
                } else {
                  await esmRes.text().catch(() => {});
                }
              }
            } else {
              await uniRes.text().catch(() => {});
            }
          } catch (e) {
            console.error("ESMFold prediction failed:", e);
          }
        }

        if (validPdbId) {
          options.moleculeId = validPdbId;
        } else if (afCifUrl) {
          options.customData = {
            url: afCifUrl,
            format: 'cif'
          };
          options.alphafoldView = true;
        } else if (esmFoldBlobUrl) {
          options.customData = {
            url: esmFoldBlobUrl,
            format: 'pdb'
          };
        } else {
          if (containerRef.current) {
            containerRef.current.innerHTML = '<div class="flex items-center justify-center h-full text-slate-400 text-sm">暂无可用三维结构 (序列过长或未收录)</div>';
          }
          return;
        }

        if (isMounted) {
          plugin.render(containerRef.current, options);
        }
      }
    };

    initPlugin();

    return () => {
      isMounted = false;
      if (containerRef.current) {
        containerRef.current.innerHTML = '';
      }
    };
  }, [pdbId, uniprotId, customStructureUrl]);

  return <div ref={containerRef} className="w-full h-full absolute inset-0 z-0" style={{ pointerEvents: 'auto' }} />;
};

// --- Toast Component ---
const Toast = ({ msg, type, onClose }: { msg: string, type: 'success' | 'info', onClose: () => void }) => {
  useEffect(() => {
    const timer = setTimeout(onClose, 3000);
    return () => clearTimeout(timer);
  }, [onClose]);

  return (
    <div className="fixed top-20 right-6 z-[200] animate-in slide-in-from-right-10 fade-in duration-300">
      <div className={`px-4 py-3 rounded-xl shadow-lg border flex items-center gap-3 ${type === 'success' ? 'bg-white border-green-200 text-green-700' : 'bg-white border-blue-200 text-blue-700'}`}>
        {type === 'success' ? <CheckCircle2 size={18} /> : <Info size={18} />}
        <span className="text-xs font-bold">{msg}</span>
      </div>
    </div>
  );
};

const App: React.FC = () => {
  const [input, setInput] = useState('');
  const [currentStep, setCurrentStep] = useState<AnalysisStep>(AnalysisStep.IDLE);
  const [progress, setProgress] = useState(0);
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [history, setHistory] = useState<AnalysisResult[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selectedCandidate, setSelectedCandidate] = useState<DrugCandidate | null>(null);
  const [activeModal, setActiveModal] = useState<ModalType>('none');
  const [systemLogs, setSystemLogs] = useState<string[]>([]);
  const logsContainerRef = useRef<HTMLDivElement>(null);
  const [activePocketIndex, setActivePocketIndex] = useState(0);
  const [toast, setToast] = useState<{msg: string, type: 'success' | 'info'} | null>(null);
  const [filterVerified, setFilterVerified] = useState(false);
  const [currentJobId, setCurrentJobId] = useState<string | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [isCancelling, setIsCancelling] = useState(false);
  const [lastGeneSymbol, setLastGeneSymbol] = useState('');
  const [health, setHealth] = useState<HealthSnapshot | null>(null);
  const [healthStatus, setHealthStatus] = useState<'checking' | 'online' | 'offline'>('checking');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // Auto-scroll logs
  useEffect(() => {
    if (logsContainerRef.current) {
      logsContainerRef.current.scrollTop = logsContainerRef.current.scrollHeight;
    }
  }, [systemLogs]);

  // Load History
  useEffect(() => {
    const saved = localStorage.getItem(HISTORY_STORAGE_KEY);
    let localHistory: AnalysisResult[] = [];
    const pendingDeletions = readPendingDeletionIds();
    try {
      const parsed = saved ? JSON.parse(saved) : [];
      if (Array.isArray(parsed)) {
        localHistory = parsed.filter(
          item => item?.gene?.symbol
            && (!item.jobId || !pendingDeletions.has(item.jobId)),
        );
        setHistory(localHistory);
      }
    } catch {
      localStorage.removeItem(HISTORY_STORAGE_KEY);
    }

    void (async () => {
      const unresolvedDeletions = await syncPendingDeletionQueue();
      const jobs = await listAnalysisJobs(10);
      const completed = jobs
        .filter(
          job => job.status === "completed"
            && job.result
            && !unresolvedDeletions.has(job.job_id),
        )
        .map(job => ({ ...job.result!, reportMarkdown: undefined }));
      const merged = [...completed, ...localHistory]
        .filter((item, index, items) =>
          items.findIndex(candidate =>
            (candidate.jobId && item.jobId)
              ? candidate.jobId === item.jobId
              : candidate.gene.symbol === item.gene.symbol
                && candidate.timestamp === item.timestamp
          ) === index
        )
        .slice(0, 10);
      setHistory(merged);
      try {
        localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(merged));
      } catch {
        // Server-backed history still works if local storage is full.
      }
    })().catch(() => {
      // Local history remains usable when the backend is offline.
    });
  }, []);

  useEffect(() => {
    if (activeModal === 'none') return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setActiveModal('none');
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [activeModal]);

  useEffect(() => {
    let active = true;
    const checkHealth = async () => {
      try {
        const snapshot = await getHealth();
        if (!active) return;
        setHealth(snapshot);
        setHealthStatus(snapshot.status === "ok" ? "online" : "offline");
        if (snapshot.status === "ok") {
          void syncPendingDeletionQueue();
        }
      } catch {
        if (active) setHealthStatus("offline");
      }
    };
    void checkHealth();
    const timer = window.setInterval(checkHealth, 30000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const saveToHistory = (newResult: AnalysisResult) => {
    setHistory(previous => {
      const compactResult: AnalysisResult = {
        ...newResult,
        reportMarkdown: undefined,
      };
      const updated = [
        compactResult,
        ...previous.filter(h => h.gene.symbol !== newResult.gene.symbol).slice(0, 9),
      ];
      try {
        localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(updated));
      } catch {
        showToast("本地历史记录空间不足，本次结果未保存到浏览器", "info");
      }
      return updated;
    });
  };

  const deleteHistoryItem = async (indexToDelete: number, e: React.MouseEvent) => {
    e.stopPropagation();
    const item = history[indexToDelete];
    const updated = history.filter((_, idx) => idx !== indexToDelete);
    setHistory(updated);
    try {
      localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(updated));
    } catch {
      // The in-memory state is still updated even if browser storage is unavailable.
    }

    if (!item?.jobId) {
      showToast("记录已删除", "info");
      return;
    }

    const pending = readPendingDeletionIds();
    pending.add(item.jobId);
    writePendingDeletionIds(pending);
    try {
      await deleteAnalysisJob(item.jobId);
      pending.delete(item.jobId);
      writePendingDeletionIds(pending);
      showToast("记录已删除", "info");
    } catch {
      showToast("本地记录已删除，服务端连接恢复后将自动同步", "info");
    }
  };

  const addLog = (message: string) => {
    setSystemLogs(prev => [...prev, `[${new Date().toLocaleTimeString()}] ${message}`]);
  };

  const showToast = (msg: string, type: 'success' | 'info' = 'success') => {
    setToast({ msg, type });
  };

  // --- Actions ---
  const handleExport = () => {
    if (!result) return;
    try {
      const backendCsv = csvUrl(result);
      if (backendCsv) {
        const link = document.createElement('a');
        link.href = backendCsv;
        link.setAttribute('download', `${result.gene.symbol}_screening_results.csv`);
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        showToast("CSV 数据导出成功", "success");
        return;
      }
      const headers = "ID,Name,Source,AffinityScore(kcal/mol),Evidence,PubChemCID\n";
      const rows = result.candidates.map(c => 
        `${c.id},"${c.name}",${c.source},${c.affinityScore},"${c.evidence.replace(/"/g, '""')}",${c.cid || ''}`
      ).join("\n");
      const blob = new Blob([headers + rows], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `${result.gene.symbol}_screening_results.csv`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      showToast("CSV 数据导出成功", "success");
    } catch (e) {
      showToast("导出失败", "info");
    }
  };

  const handleReportDownload = () => {
    if (!result) return;
    const url = reportUrl(result);
    if (!url) {
      showToast("当前记录没有后端报告", "info");
      return;
    }
    window.open(url, "_blank", "noopener,noreferrer");
    showToast("正在打开分析报告", "success");
  };

  const handleCopySummary = async () => {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(`${result.gene.symbol} Analysis Summary:\n${result.summary}\n\n[Ark Intelligent Drug Discovery Platform]`);
      showToast("摘要已复制到剪贴板", "success");
    } catch {
      showToast("浏览器未允许访问剪贴板", "info");
    }
  };

  const handleShare = async () => {
    if (!result) return;
    const shareData = {
      title: `Ark Analysis: ${result.gene.symbol}`,
      text: `Check out the drug screening results for ${result.gene.symbol}. Target: ${result.gene.fullName}`,
      url: window.location.href
    };
    if (navigator.share) {
      try {
        await navigator.share(shareData);
      } catch {
        showToast("已取消分享", "info");
      }
    } else {
      try {
        await navigator.clipboard.writeText(window.location.href);
        showToast("页面链接已复制", "success");
      } catch {
        showToast("浏览器未允许访问剪贴板", "info");
      }
    }
  };

  const handleExternalLink = () => {
    if (!result) return;
    if (result.pdbId?.startsWith('AF-')) {
      window.open(
        `https://alphafold.ebi.ac.uk/entry/${result.gene.uniprotId || result.pdbId.replace('AF-', '')}`,
        '_blank',
        'noopener,noreferrer',
      );
    } else if (result.pdbId) {
      window.open(`https://www.rcsb.org/structure/${result.pdbId}`, '_blank');
    } else {
      window.open(`https://alphafold.ebi.ac.uk/search/text/${result.gene.uniprotId || result.gene.symbol}`, '_blank');
    }
    showToast("正在跳转至外部数据库...", "info");
  };

  const handleReturnHome = () => {
    if (isRunning) {
      showToast("当前任务正在运行，请先取消任务", "info");
      return;
    }
    setResult(null);
    setSelectedCandidate(null);
    setCurrentStep(AnalysisStep.IDLE);
    setProgress(0);
    setError(null);
    setSystemLogs([]);
    setActivePocketIndex(0);
    setMobileMenuOpen(false);
  };

  const openHistoryResult = (savedResult: AnalysisResult) => {
    setResult(savedResult);
    setSelectedCandidate(savedResult.candidates?.[0] || null);
    setSystemLogs([]);
    setError(null);
    setCurrentStep(AnalysisStep.COMPLETED);
    setProgress(100);
    setActivePocketIndex(0);
    setFilterVerified(false);
  };

  const runPipeline = async (geneSymbol: string) => {
    if (isRunning) return;
    try {
      setIsRunning(true);
      setIsCancelling(false);
      setCurrentJobId(null);
      setLastGeneSymbol(geneSymbol);
      setError(null);
      setResult(null);
      setSelectedCandidate(null);
      setSystemLogs([]);
      setActivePocketIndex(0);
      setFilterVerified(false);
      
      addLog(`初始化分析管线: 目标基因 ${geneSymbol}`);
      setCurrentStep(AnalysisStep.TARGET_VALIDATION);
      const stepMap: Record<JobSnapshot['step'], AnalysisStep> = {
        IDLE: AnalysisStep.IDLE,
        TARGET_VALIDATION: AnalysisStep.TARGET_VALIDATION,
        STRUCTURE_PREDICTION: AnalysisStep.STRUCTURE_PREDICTION,
        POCKET_ANALYSIS: AnalysisStep.POCKET_ANALYSIS,
        VIRTUAL_SCREENING: AnalysisStep.VIRTUAL_SCREENING,
        VISUAL_VALIDATION: AnalysisStep.VISUAL_VALIDATION,
        COMPLETED: AnalysisStep.COMPLETED,
      };
      const finalResult = await runAnalysis(
        geneSymbol,
        (snapshot) => {
          setCurrentStep(stepMap[snapshot.step] || AnalysisStep.TARGET_VALIDATION);
          setProgress(snapshot.progress);
          setSystemLogs(snapshot.logs);
        },
        undefined,
        setCurrentJobId,
      );

      setResult(finalResult);
      saveToHistory(finalResult);
      setCurrentStep(AnalysisStep.COMPLETED);
      setProgress(100);
      setSelectedCandidate(finalResult.candidates[0] || null);
      showToast("计算流程完成，分析报告已生成", "success");
    } catch (err) {
      console.error(err);
      const message = err instanceof Error ? err.message : "后端计算服务响应异常";
      if (message.includes("取消")) {
        showToast("任务已取消", "info");
        addLog("[CANCEL] 用户取消了任务。");
      } else {
        setError(`分析中断：${message}`);
      }
    } finally {
      setIsRunning(false);
      setIsCancelling(false);
      setCurrentJobId(null);
    }
  };

  const handleCancelAnalysis = async () => {
    if (!currentJobId || isCancelling) return;
    setIsCancelling(true);
    try {
      await cancelAnalysis(currentJobId);
      showToast("已发送取消请求", "info");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "取消任务失败", "info");
      setIsCancelling(false);
    }
  };

  const radarData = useMemo(() => {
    if (!selectedCandidate || !selectedCandidate.properties) return [];
    const p = selectedCandidate.properties;
    return [
      { subject: 'MW (Size)', A: Math.min(100, (p.mw / 600) * 100), fullMark: 100 },
      { subject: 'LogP (Lipo)', A: Math.min(100, Math.max(0, ((p.logP + 2) / 8) * 100)), fullMark: 100 },
      { subject: 'HBD', A: Math.min(100, (p.hbd / 5) * 100), fullMark: 100 },
      { subject: 'HBA', A: Math.min(100, (p.hba / 10) * 100), fullMark: 100 },
      { subject: 'TPSA', A: Math.min(100, (p.tpsa / 150) * 100), fullMark: 100 },
    ];
  }, [selectedCandidate]);

  const displayedCandidates = useMemo(() => {
    if (!result) return [];
    if (!filterVerified) return result.candidates;
    return result.candidates.filter(c => Boolean(c.cid));
  }, [result, filterVerified]);

  // Modal Components (Database & About)
  const DatabaseModal = () => (
    <div className="fixed inset-0 z-[100] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={() => setActiveModal('none')} />
      <div role="dialog" aria-modal="true" aria-label="数据库与数据源" className="bg-white rounded-2xl w-full max-w-3xl max-h-[90vh] shadow-2xl relative overflow-hidden animate-in fade-in zoom-in-95 duration-200 flex flex-col">
        <div className="p-6 border-b border-slate-100 flex justify-between items-center bg-slate-50/50">
          <div className="flex items-center gap-3">
             <div className="p-2 bg-blue-100 text-blue-600 rounded-xl">
               <Database size={20} />
             </div>
             <div>
               <h3 className="text-lg font-black text-slate-900">数据库与数据源</h3>
               <p className="text-[10px] text-slate-500 font-bold uppercase tracking-widest">Data provenance</p>
             </div>
          </div>
          <button aria-label="关闭数据库说明" onClick={() => setActiveModal('none')} className="p-2 hover:bg-slate-100 rounded-full transition-colors"><X size={18} className="text-slate-400" /></button>
        </div>
        <div className="p-6 overflow-y-auto">
          <div className="grid gap-3">
            {DATABASES.map((db, i) => (
              <div key={i} className="flex flex-col gap-3 p-3 rounded-xl border border-slate-100 hover:border-blue-200 hover:bg-blue-50/30 transition-all group sm:flex-row sm:items-center sm:justify-between">
                 <div className="flex items-center gap-4">
                    <span className={`px-2 py-1 rounded-md text-[10px] font-black w-20 text-center ${db.color}`}>{db.name}</span>
                    <div>
                       <p className="text-sm font-bold text-slate-700">{db.type}</p>
                       <p className="text-[10px] text-slate-400">分析时实时查询，不保存整库副本</p>
                    </div>
                 </div>
                 <div className="text-left sm:text-right">
                    <p className="text-base font-black text-slate-900">{db.count}</p>
                    <div className={`text-[9px] font-bold flex items-center gap-1 sm:justify-end ${db.active ? 'text-green-600' : 'text-slate-400'}`}>
                      <div className={`w-1.5 h-1.5 rounded-full ${db.active ? 'bg-green-500' : 'bg-slate-300'}`} />
                      {db.active ? "已接入" : "仅参考"}
                    </div>
                 </div>
              </div>
            ))}
          </div>
          <div className="mt-6 p-3 bg-slate-50 rounded-xl text-[10px] text-slate-500 leading-relaxed flex gap-2">
             <Info className="shrink-0 text-blue-500" size={14} />
             当前分析使用 UniProt、RCSB PDB、ChEMBL、PubChem 等公开接口。请以报告中的数据来源和限制说明为准。
          </div>
        </div>
      </div>
    </div>
  );

  const AboutModal = () => (
    <div className="fixed inset-0 z-[100] flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-900/40 backdrop-blur-sm" onClick={() => setActiveModal('none')} />
      <div role="dialog" aria-modal="true" aria-label="关于平台" className="bg-white rounded-2xl w-full max-w-2xl max-h-[90vh] shadow-2xl relative overflow-auto animate-in fade-in zoom-in-95 duration-200">
        <div className="h-24 gene-gradient relative">
           <div className="absolute -bottom-6 left-8 p-3 bg-white rounded-xl shadow-lg">
              <Dna size={28} className="text-blue-600" />
           </div>
        </div>
        <div className="pt-10 px-8 pb-8">
           <h3 className="text-xl font-black text-slate-900 mb-1">关于方舟智药</h3>
           <p className="text-xs font-medium text-slate-500 uppercase tracking-widest mb-6">Ark Intelligent Drug Discovery Platform</p>
           
           <div className="space-y-6 text-slate-600 text-sm leading-relaxed">
              <p>
                方舟智药是一个<strong>以靶标基因为统一入口</strong>的集成化计算药物筛选与证据评估平台。
              </p>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                 <div className="p-4 bg-slate-50 rounded-xl border border-slate-100">
                    <h4 className="font-bold text-slate-900 mb-2 text-xs flex items-center gap-2"><Cpu size={14}/> 核心技术</h4>
                    <ul className="text-[10px] space-y-1 text-slate-500">
                       <li>• 大语言模型辅助解释 ({health?.deepseek_configured ? '已配置' : '本地规则回退'})</li>
                       <li>• UniProt / ChEMBL / PubChem</li>
                       <li>• P2Rank / fpocket / AutoDock Vina</li>
                    </ul>
                 </div>
                 <div className="p-4 bg-slate-50 rounded-xl border border-slate-100">
                    <h4 className="font-bold text-slate-900 mb-2 text-xs flex items-center gap-2"><Globe size={14}/> 愿景</h4>
                    <p className="text-[10px] text-slate-500">
                       构建可复用、可扩展、可验证的计算药物发现流程。
                    </p>
                 </div>
              </div>
              <p className="text-[10px] text-slate-400 pt-4 border-t border-slate-100">
                 版本: v3.0.0 (Computation Backend) | 开发团队: 方舟智药项目组
              </p>
           </div>
        </div>
        <button aria-label="关闭平台说明" onClick={() => setActiveModal('none')} className="absolute top-4 right-4 p-2 bg-white/20 hover:bg-white/40 text-white rounded-full backdrop-blur-md transition-colors">
           <X size={18} />
        </button>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[#f8fafc] text-slate-900 font-sans selection:bg-blue-100 selection:text-blue-700">
      {toast && <Toast msg={toast.msg} type={toast.type} onClose={() => setToast(null)} />}
      {activeModal === 'databases' && <DatabaseModal />}
      {activeModal === 'about' && <AboutModal />}
      
      {/* 顶部导航 */}
      <header className="sticky top-0 z-50 bg-white/90 backdrop-blur-md border-b border-slate-200 shadow-sm">
        <div className="max-w-[1600px] mx-auto px-6 h-14 flex items-center justify-between">
          <div className="flex items-center gap-3 group cursor-pointer" onClick={handleReturnHome}>
            <div className="w-8 h-8 gene-gradient rounded-lg flex items-center justify-center text-white shadow-md shadow-blue-200 group-hover:scale-105 transition-transform">
              <Dna size={18} />
            </div>
            <div>
              <h1 className="font-bold text-base tracking-tight leading-none">方舟智药 <span className="text-blue-600 font-black italic">ARK</span></h1>
              <p className="mt-0.5 hidden text-[9px] font-bold uppercase tracking-widest text-slate-400 sm:block">Intelligent Drug Discovery</p>
            </div>
          </div>

          <div className="hidden md:flex items-center bg-slate-100 rounded-full p-1 gap-1">
            <button 
              onClick={handleReturnHome}
              className="text-[11px] font-bold text-slate-700 bg-white shadow-sm rounded-full px-4 py-1.5 hover:text-blue-600 transition-all"
            >
              筛选控制台
            </button>
            <button 
              onClick={() => setActiveModal('databases')}
              className="text-[11px] font-bold text-slate-500 hover:text-slate-900 hover:bg-white/50 rounded-full px-4 py-1.5 transition-all"
            >
              数据库概览
            </button>
            <button 
              onClick={() => setActiveModal('about')}
              className="text-[11px] font-bold text-slate-500 hover:text-slate-900 hover:bg-white/50 rounded-full px-4 py-1.5 transition-all"
            >
              关于平台
            </button>
          </div>

          <div className="flex items-center gap-2 sm:gap-4">
             <div
               className="flex items-center gap-2 px-3 py-1 bg-slate-50 rounded-md border border-slate-200"
               title={health ? `Vina: ${health.tools.vina ? '可用' : '缺失'}；P2Rank: ${health.tools.p2rank ? '可用' : '缺失'}` : '正在检查后端服务'}
             >
                <Server size={12} className="text-slate-400" />
                <span className="whitespace-nowrap text-[10px] font-bold text-slate-500">
                  {healthStatus === 'online' ? 'API 在线' : healthStatus === 'checking' ? 'API 检查中' : 'API 离线'}
                </span>
                <div className={`w-1.5 h-1.5 rounded-full ${healthStatus === 'online' ? 'bg-green-500 animate-pulse' : healthStatus === 'checking' ? 'bg-amber-400' : 'bg-red-500'}`}></div>
             </div>
             <button
               type="button"
               aria-label="打开移动导航"
               aria-expanded={mobileMenuOpen}
               onClick={() => setMobileMenuOpen(open => !open)}
               className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 md:hidden"
             >
               {mobileMenuOpen ? <X size={16} /> : <Menu size={16} />}
             </button>
          </div>
        </div>
        {mobileMenuOpen && (
          <div className="absolute right-4 top-14 z-50 w-44 overflow-hidden rounded-xl border border-slate-200 bg-white p-1 shadow-xl md:hidden">
            <button
              type="button"
              onClick={handleReturnHome}
              className="w-full rounded-lg px-3 py-2 text-left text-xs font-bold text-slate-700 hover:bg-slate-50"
            >
              筛选控制台
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveModal('databases');
                setMobileMenuOpen(false);
              }}
              className="w-full rounded-lg px-3 py-2 text-left text-xs font-bold text-slate-700 hover:bg-slate-50"
            >
              数据库概览
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveModal('about');
                setMobileMenuOpen(false);
              }}
              className="w-full rounded-lg px-3 py-2 text-left text-xs font-bold text-slate-700 hover:bg-slate-50"
            >
              关于平台
            </button>
          </div>
        )}
      </header>

      <div className="max-w-[1600px] mx-auto px-6 py-6 grid grid-cols-1 lg:grid-cols-12 gap-6">
        
        {/* 左侧栏: 搜索与历史 (Sticky Layout) */}
        <aside className="lg:col-span-3 space-y-4 lg:sticky lg:top-20 lg:h-[calc(100vh-6rem)] lg:overflow-y-auto pr-1 pb-4">
          <section className="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm">
            <h3 className="text-xs font-black text-slate-400 uppercase tracking-widest mb-3 flex items-center gap-2">
              <Search size={12} /> 启动新筛选
            </h3>
            <form onSubmit={(e) => { e.preventDefault(); if(input && !isRunning) runPipeline(input.toUpperCase()); }} className="space-y-3">
              <div className="relative">
                <input 
                  type="text" 
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder="输入 Gene Symbol (如 EGFR)..."
                  className="w-full pl-3 pr-10 py-2.5 bg-slate-50 border border-slate-200 rounded-xl focus:ring-2 focus:ring-blue-500 outline-none transition-all text-sm font-medium"
                />
                <button
                  type="submit"
                  disabled={isRunning || !input.trim()}
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-blue-600 hover:scale-110 transition-transform disabled:cursor-not-allowed disabled:text-slate-300 disabled:hover:scale-100"
                >
                  {isRunning ? <Loader2 size={16} className="animate-spin" /> : <ArrowRight size={16} />}
                </button>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {['KRAS', 'EGFR', 'TP53', 'BRCA1'].map(g => (
                  <button key={g} type="button" disabled={isRunning} onClick={() => setInput(g)} className="text-[10px] font-bold px-2 py-1 bg-slate-100 text-slate-500 rounded-md hover:bg-blue-50 hover:text-blue-600 transition-colors disabled:cursor-not-allowed disabled:opacity-50">{g}</button>
                ))}
              </div>
            </form>
          </section>

          <section className="bg-white p-5 rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
            <h3 className="text-xs font-black text-slate-400 uppercase tracking-widest mb-3 flex items-center gap-2">
              <History size={12} /> 最近检索记录
            </h3>
            <div className="space-y-1">
              {history.length === 0 ? (
                <p className="text-[10px] text-slate-400 text-center py-4">暂无历史记录</p>
              ) : (
                history.map((h, i) => (
                  <div 
                    key={h.jobId || `${h.gene.symbol}-${h.timestamp || i}`} 
                    className="w-full flex items-center justify-between p-2 rounded-xl hover:bg-slate-50/80 border border-transparent hover:border-slate-100 transition-all group text-left"
                  >
                    <button 
                      onClick={() => openHistoryResult(h)}
                      className="flex-1 flex items-center gap-3 text-left overflow-hidden min-w-0"
                    >
                      <div className="w-8 h-8 rounded-lg bg-blue-50 flex items-center justify-center text-blue-600 font-bold text-xs group-hover:bg-blue-600 group-hover:text-white transition-colors shadow-sm shrink-0">
                        {h.gene.symbol[0]}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <p className="text-xs font-bold text-slate-700 group-hover:text-blue-700 truncate">{h.gene.symbol}</p>
                          {h.validation?.passed && (
                            <span className="shrink-0 rounded bg-green-50 px-1 py-0.5 text-[8px] font-bold text-green-600">重对接验证通过</span>
                          )}
                        </div>
                        <p className="truncate text-[9px] text-slate-400">
                          {h.pdbId || '结构未记录'} · {h.candidates?.length || 0} 个候选 · {new Date(h.timestamp || Date.now()).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}
                        </p>
                      </div>
                    </button>
                    <div className="flex items-center gap-1.5 pl-2 shrink-0">
                      <button
                        onClick={(e) => deleteHistoryItem(i, e)}
                        className="p-1 px-1.5 rounded-lg text-slate-400 hover:text-red-500 hover:bg-red-50 transition-colors opacity-100 sm:opacity-0 sm:group-hover:opacity-100 focus:opacity-100"
                        title="删除记录"
                      >
                        <Trash2 size={11} />
                      </button>
                      <ChevronRight size={12} className="text-slate-300 group-hover:text-slate-400 transition-colors" />
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>
        </aside>

        {/* 主内容区 */}
        <main className="lg:col-span-9 space-y-6">
          
          {/* 状态指示器与日志 (Side-by-Side on Desktop) */}
          {currentStep !== AnalysisStep.IDLE && (
            <div className="bg-white rounded-3xl border border-slate-200 shadow-sm overflow-hidden flex flex-col xl:flex-row">
               {/* Progress Area */}
               <div className="p-6 flex-1 border-b xl:border-b-0 xl:border-r border-slate-100">
                   <div className="flex items-center justify-between mb-4">
                      <div className="space-y-0.5">
                        <h2 className="text-lg font-black text-slate-900 flex items-center gap-2">
                           <Activity size={18} className="text-blue-600" /> {STEP_LABELS[currentStep]}
                        </h2>
                        <p className="text-[10px] text-slate-400 font-medium">Computational Pipeline v3.0</p>
                      </div>
                      <div className="flex items-center gap-3">
                        {isRunning && currentJobId && (
                          <button
                            type="button"
                            onClick={handleCancelAnalysis}
                            disabled={isCancelling}
                            className="flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1.5 text-[10px] font-bold text-red-600 hover:bg-red-100 disabled:opacity-50"
                          >
                            <X size={12} />
                            {isCancelling ? "取消中" : "取消任务"}
                          </button>
                        )}
                        <span className="text-2xl font-black text-blue-600">{progress}%</span>
                      </div>
                   </div>
                   <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden mb-6">
                      <div className="h-full bg-blue-600 rounded-full transition-all duration-1000 ease-out" style={{ width: `${progress}%` }} />
                   </div>
                   <div className="flex justify-between items-center gap-1">
                      {Object.values(AnalysisStep).filter(s => ![AnalysisStep.IDLE, AnalysisStep.COMPLETED].includes(s)).map((s, i) => (
                        <div key={s} className="flex flex-col items-center gap-1.5 flex-1">
                          <div className={`w-1.5 h-1.5 rounded-full ${progress > (i+1)*20 ? 'bg-blue-600' : 'bg-slate-200'}`} />
                          <span className={`text-[8px] font-bold text-center leading-tight hidden sm:block ${currentStep === s ? 'text-blue-600' : 'text-slate-300'}`}>{STEP_LABELS[s]}</span>
                        </div>
                      ))}
                   </div>
               </div>
               
               {/* Real-time System Log Terminal */}
               <div className="p-0 bg-slate-900 xl:w-[400px] flex flex-col xl:h-auto xl:max-h-40">
                  <div className="px-4 py-2 border-b border-slate-800 flex items-center gap-2 bg-slate-950/50 shrink-0">
                    <Terminal size={10} className="text-slate-500" />
                    <span className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">Console Output</span>
                  </div>
                  <div 
                    ref={logsContainerRef}
                    className="flex-1 p-4 font-mono text-[10px] overflow-y-auto max-h-32 xl:max-h-none space-y-1.5 custom-scrollbar"
                  >
                    {systemLogs.map((log, i) => (
                      <div key={i} className="text-green-400/90 break-all leading-relaxed">
                        <span className="text-slate-600 mr-2 opacity-50">&gt;</span>{log}
                      </div>
                    ))}
                    {currentStep !== AnalysisStep.COMPLETED && (
                      <div className="w-1.5 h-3 bg-green-500 animate-pulse inline-block align-middle ml-2" />
                    )}
                  </div>
               </div>
            </div>
          )}

          {error && (
            <div className="rounded-2xl border border-red-200 bg-red-50 p-5 text-red-800 shadow-sm">
              <div className="flex items-start gap-3">
                <AlertCircle size={18} className="mt-0.5 shrink-0" />
                <div className="min-w-0 flex-1">
                  <h3 className="text-sm font-black">计算任务未完成</h3>
                  <p className="mt-1 break-words text-xs leading-relaxed">{error}</p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => lastGeneSymbol && runPipeline(lastGeneSymbol)}
                      disabled={isRunning}
                      className="rounded-lg bg-red-600 px-3 py-1.5 text-[10px] font-bold text-white hover:bg-red-700 disabled:opacity-50"
                    >
                      重试任务
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setError(null);
                        setCurrentStep(AnalysisStep.IDLE);
                        setProgress(0);
                      }}
                      className="rounded-lg border border-red-200 bg-white px-3 py-1.5 text-[10px] font-bold text-red-700 hover:bg-red-100"
                    >
                      关闭提示
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          {result ? (
            <div className="space-y-6 animate-in fade-in slide-in-from-bottom-8 duration-700">
              
              {/* 第一行: 蛋白质视图与基本面 (Compact Height) */}
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 items-stretch">
                
                {/* 3D Viewer */}
                <div className="bg-slate-950 rounded-3xl overflow-hidden shadow-xl min-h-[400px] xl:min-h-[500px] h-full flex flex-col border border-slate-800">
                  {/* Header (Solid background, not overlaid) */}
                  <div className="bg-slate-900 p-4 border-b border-slate-800 flex justify-between items-center gap-3 z-10 relative">
                     <div className="flex min-w-0 items-center gap-3">
                        <h4 className="shrink-0 whitespace-nowrap text-sm font-black text-white flex items-center gap-2"><Box size={14} className="text-blue-400" /> 交互式结构解析</h4>
                        <div className="h-4 w-px bg-slate-700 hidden sm:block"></div>
                        <div className="hidden min-[1360px]:flex gap-3">
                           <div className="text-[10px] font-bold text-slate-400">Source <span className="text-slate-200 ml-1">{result.complexStructureUrl ? `Vina complex (${result.pdbId})` : result.pdbId ? `RCSB PDB (${result.pdbId})` : 'AlphaFold Prediction'}</span></div>
                           <div className="text-[10px] font-bold text-slate-400">Quality <span className="text-green-400 ml-1">{result.pdbId ? 'Experimental' : 'In Silico'}</span></div>
                        </div>
                     </div>
                     <button 
                       onClick={handleExternalLink}
                       className="w-8 h-8 rounded-full bg-slate-800 flex items-center justify-center text-slate-300 hover:bg-slate-700 hover:text-white transition-colors flex-shrink-0"
                       title="查看外部数据库原始记录"
                     >
                        <ExternalLink size={14} />
                     </button>
                  </div>

                  {/* 3D Viewer Area (Takes remaining space) */}
                  <div className="flex-1 relative min-h-[300px]">
                    <ProteinViewer
                      pdbId={result.pdbId}
                      uniprotId={result.gene.uniprotId}
                      customStructureUrl={result.complexStructureUrl}
                    />
                  </div>

                  {/* Footer Controls (Solid background, not overlaid) */}
                  <div className="bg-slate-900 p-4 border-t border-slate-800 z-10 relative">
                     <div className="flex flex-col gap-3">
                         <div className="flex flex-wrap gap-2">
                            {result.pockets.map((p, idx) => (
                              <button 
                                key={idx} 
                                onClick={() => setActivePocketIndex(idx)}
                                className={`px-3 py-1.5 rounded-lg text-xs font-black border transition-all ${activePocketIndex === idx ? 'bg-blue-600 border-blue-500 text-white shadow-lg shadow-blue-500/20' : 'bg-slate-800 border-slate-700 text-slate-400 hover:text-slate-200 hover:bg-slate-700'}`}
                              >
                                {p}
                              </button>
                            ))}
                         </div>
                         <div className="bg-slate-950 p-3 rounded-xl border border-slate-800 min-h-[60px] flex items-center">
                           <p className="text-slate-300 text-xs font-medium leading-relaxed" key={activePocketIndex}>
                              {result.pocketDetails?.[activePocketIndex]?.description ||
                                "该口袋来自后端结构分析任务；详细坐标与残基信息可在报告中查看。"}
                           </p>
                         </div>
                     </div>
                  </div>
                </div>

                {/* 靶标详情卡 (Refined Padding) */}
                <div className="bg-white rounded-3xl border border-slate-200 p-6 xl:p-8 shadow-sm flex flex-col h-full">
                   <div className="mb-6">
                      <div className="flex items-center justify-between mb-2">
                        <span className="px-2.5 py-0.5 bg-blue-50 text-blue-600 rounded-full text-[9px] font-black uppercase tracking-widest border border-blue-100">Target Profile</span>
                        <div className="flex gap-2">
                             <button onClick={handleCopySummary} className="p-1.5 bg-slate-50 text-slate-400 hover:text-blue-600 rounded-lg transition-colors" title="复制摘要"><FileText size={14} /></button>
                             <button onClick={handleShare} className="p-1.5 bg-slate-50 text-slate-400 hover:text-blue-600 rounded-lg transition-colors" title="分享结果"><Share2 size={14} /></button>
                        </div>
                      </div>
                      <h2 className="text-4xl font-black text-slate-900 tracking-tighter">{result.gene.symbol}</h2>
                      <p className="text-slate-400 font-bold text-sm line-clamp-2">{result.gene.fullName}</p>
                   </div>

                   <div className="flex-1 space-y-4">
                      <div className="grid grid-cols-2 gap-3">
                        <div className="p-3 bg-slate-50 rounded-xl border border-slate-100">
                          <p className="text-[9px] font-bold text-slate-400 uppercase tracking-widest mb-0.5">UniProt ID</p>
                          <p className="text-xs font-black text-slate-700 font-mono">{result.gene.uniprotId || 'N/A'}</p>
                        </div>
                        <div className="p-3 bg-slate-50 rounded-xl border border-slate-100">
                          <p className="text-[9px] font-bold text-slate-400 uppercase tracking-widest mb-0.5">Structure ID</p>
                          <p className="text-xs font-black text-slate-700">{result.pdbId || 'AF-Model'}</p>
                        </div>
                      </div>

                      <div className="space-y-1.5">
                         <p className="text-[9px] font-bold text-slate-400 uppercase tracking-widest flex items-center gap-1.5"><Info size={10}/> UniProt 疾病关联注释</p>
                         <div className="flex flex-wrap gap-1.5">
                            {result.gene.diseaseAssociation.slice(0, 5).map(d => (
                              <span key={d} className="px-2 py-0.5 bg-red-50 text-red-600 border border-red-100 rounded text-[10px] font-bold">{d}</span>
                            ))}
                         </div>
                          <p className="text-[9px] leading-relaxed text-slate-400">
                            疾病名称来自 UniProt 注释，表示数据库记录的关联信息，不等同于本项目验证的因果关系。
                          </p>
                      </div>

                      <div className="p-4 bg-blue-50/50 rounded-2xl border border-blue-100/50 italic text-slate-600 text-xs leading-relaxed max-h-32 overflow-y-auto custom-scrollbar">
                        “{result.summary}”
                      </div>

                      {(result.validation || result.structureReason) && (
                        <div className="grid gap-2">
                          {result.validation && (
                            <div className={`rounded-xl border p-3 text-[10px] ${result.validation.passed ? 'border-green-200 bg-green-50 text-green-800' : 'border-amber-200 bg-amber-50 text-amber-800'}`}>
                              <div className="flex items-center justify-between gap-3">
                                <span className="font-black">共晶配体重新对接</span>
                                <span className="font-bold">
                                  {result.validation.passed
                                    ? "协议通过"
                                    : result.validation.status === "not_available"
                                      ? "无对照配体"
                                      : "需谨慎解释"}
                                </span>
                              </div>
                              <p className="mt-1 leading-relaxed">
                                {result.validation.rmsd != null
                                  ? `RMSD ${result.validation.rmsd.toFixed(2)} Å，对照 Vina ${result.validation.vinaScore?.toFixed(2) ?? "N/A"} kcal/mol。`
                                  : result.validation.notes}
                              </p>
                            </div>
                          )}
                          {result.structureReason && (
                            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-[10px] text-slate-600">
                              <span className="font-black text-slate-800">结构适用性评分 {result.structureScore?.toFixed(2) ?? "N/A"}</span>
                              <p className="mt-1 leading-relaxed">{result.structureReason}</p>
                            </div>
                          )}
                        </div>
                      )}
                   </div>
                </div>
              </div>

              {/* 优先候选化合物的二维结构展示 */}
              {selectedCandidate && (
                <div className="bg-white rounded-3xl border border-slate-200 shadow-sm overflow-hidden flex flex-col md:flex-row relative">
                  <div className="absolute top-0 right-0 p-6 opacity-5 pointer-events-none">
                    <Microscope size={120} />
                  </div>
                  
                  {/* 2D Image Area */}
                  <div className="w-full md:w-1/3 bg-slate-50/50 border-b md:border-b-0 md:border-r border-slate-100 p-8 flex flex-col items-center justify-center relative group min-h-[240px]">
                    <div className="absolute inset-0 bg-[url('data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMjAiIGhlaWdodD0iMjAiIHhtbG5zPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwL3N2ZyI+PGNpcmNsZSBjeD0iMiIgY3k9IjIiIHI9IjEiIGZpbGw9IiNlMmU4ZjAiLz48L3N2Zz4=')] opacity-50" />
                    <div className="absolute top-4 left-4 z-20">
                      <span className="px-3 py-1.5 bg-white border border-slate-200 rounded-lg text-[10px] font-black text-slate-600 uppercase tracking-widest shadow-sm flex items-center gap-1.5">
                        <Layers size={14} className="text-blue-600"/> 2D Structure
                      </span>
                    </div>
                    {selectedCandidate.imageUrl ? (
                      <img 
                        src={selectedCandidate.imageUrl} 
                        alt={selectedCandidate.name} 
                        className="w-full h-48 object-contain mix-blend-multiply relative z-10 group-hover:scale-110 transition-transform duration-500" 
                      />
                    ) : (
                      <div className="h-48 flex flex-col items-center justify-center text-slate-300 relative z-10">
                        <Box size={32} className="mb-2 opacity-50"/>
                        <span className="text-xs font-bold">暂无 2D 结构图</span>
                      </div>
                    )}
                  </div>
                  
                  {/* Compound Details */}
                  <div className="w-full md:w-2/3 p-8 flex flex-col justify-center relative z-10">
                    <div className="flex flex-wrap items-center gap-3 mb-4">
                      <span className="px-3 py-1 bg-blue-50 text-blue-600 rounded-full text-[10px] font-black uppercase tracking-widest border border-blue-100">
                        优先候选化合物
                      </span>
                      {selectedCandidate.cid && (
                        <span className="flex items-center gap-1.5 px-3 py-1 bg-green-50 text-green-600 border border-green-100 rounded-full text-[10px] font-bold">
                          <CheckCircle2 size={12} /> PubChem 理化性质
                        </span>
                      )}
                      <span className="px-3 py-1 bg-slate-100 text-slate-500 rounded-full text-[10px] font-bold border border-slate-200">
                        {selectedCandidate.source}
                      </span>
                    </div>
                    
                    <h2 className="text-3xl font-black text-slate-900 mb-1">{selectedCandidate.name}</h2>
                    <p className="text-sm font-mono text-slate-400 mb-6">{selectedCandidate.id}</p>
                    
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-6 mb-6">
                      <div>
                        <p className="text-[10px] font-bold text-slate-400 uppercase mb-1 flex items-center gap-1"><Target size={10}/> Vina 对接评分</p>
                        <p className="text-2xl font-black text-blue-600">{selectedCandidate.affinityScore.toFixed(2)} <span className="text-xs text-slate-400 font-normal">kcal/mol</span></p>
                      </div>
                      <div>
                        <p className="text-[10px] font-bold text-slate-400 uppercase mb-1">Molecular Weight</p>
                        <p className="text-2xl font-black text-slate-700">{selectedCandidate.properties?.mw?.toFixed(1) ?? 'N/A'} <span className="text-xs text-slate-400 font-normal">Da</span></p>
                      </div>
                      <div>
                        <p className="text-[10px] font-bold text-slate-400 uppercase mb-1">LogP</p>
                        <p className="text-2xl font-black text-slate-700">{selectedCandidate.properties?.logP?.toFixed(2) ?? 'N/A'}</p>
                      </div>
                      <div>
                        <p className="text-[10px] font-bold text-slate-400 uppercase mb-1">TPSA</p>
                        <p className="text-2xl font-black text-slate-700">{selectedCandidate.properties?.tpsa?.toFixed(1) ?? 'N/A'} <span className="text-xs text-slate-400 font-normal">Å²</span></p>
                      </div>
                    </div>

                    <div className="space-y-3">
                      <div className="grid gap-3 md:grid-cols-2">
                        <div className="rounded-xl border border-emerald-100 bg-emerald-50/60 p-4">
                          <p className="mb-1.5 text-[10px] font-bold uppercase tracking-widest text-emerald-700">ChEMBL 实验活性</p>
                          <p className="text-xs leading-relaxed text-slate-600">
                            {formatActivityEvidence(selectedCandidate)}
                          </p>
                        </div>
                        <div className="rounded-xl border border-blue-100 bg-blue-50/60 p-4">
                          <p className="mb-1.5 text-[10px] font-bold uppercase tracking-widest text-blue-700">AutoDock Vina 分子对接</p>
                          <p className="text-xs leading-relaxed text-slate-600">
                            {formatDockingEvidence(selectedCandidate)}
                          </p>
                        </div>
                      </div>
                      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                        <p className="mb-1.5 flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-widest text-slate-500"><Zap size={12}/> 计算解释</p>
                        <p className="text-xs leading-relaxed text-slate-600">{selectedCandidate.evidence}</p>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* 第二行: 筛选结果与药化雷达图 */}
              <div className="grid grid-cols-1 items-start xl:grid-cols-12 gap-6">
                
                {/* 候选化合物评估列表 */}
                <div className="xl:col-span-8 bg-white rounded-3xl border border-slate-200 shadow-sm overflow-hidden flex flex-col">
                  <div className="px-4 py-4 border-b border-slate-100 flex flex-col gap-3 bg-slate-50/50 sm:px-6 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                      <h3 className="text-sm font-black text-slate-900 sm:text-base">候选化合物评估集</h3>
                      <p className="text-[10px] text-slate-400 font-medium mt-0.5">来自 ChEMBL 实验活性记录，依据 AutoDock Vina 结果重排</p>
                    </div>
                    <div className="flex shrink-0 gap-2 self-end sm:self-auto">
                       <button 
                         onClick={() => { setFilterVerified(!filterVerified); showToast(filterVerified ? "显示全部候选化合物" : "仅显示具有 PubChem 理化性质的候选化合物", "info"); }}
                         className={`p-1.5 transition-colors ${filterVerified ? 'text-blue-600 bg-blue-100 rounded-lg' : 'text-slate-400 hover:text-slate-900'}`}
                         title="筛选：仅显示具有 PubChem 理化性质的候选化合物"
                       >
                         <Filter size={16} />
                       </button>
                       <button 
                         onClick={handleExport}
                         className="flex items-center gap-1.5 px-3 py-1.5 bg-blue-600 text-white rounded-lg text-[10px] font-bold hover:bg-blue-700 transition-colors"
                         title="导出 CSV"
                       >
                          <Download size={12} /> 导出
                       </button>
                       <button
                         onClick={handleReportDownload}
                         className="flex items-center gap-1.5 px-3 py-1.5 bg-slate-900 text-white rounded-lg text-[10px] font-bold hover:bg-slate-700 transition-colors"
                         title="打开 Markdown 分析报告"
                       >
                          <FileText size={12} /> 报告
                       </button>
                    </div>
                  </div>

                  <div className="overflow-x-auto">
                    <table className="w-full text-left">
                      <thead>
                        <tr className="border-b border-slate-50">
                          <th className="px-4 py-3 text-[9px] font-black text-slate-400 uppercase tracking-widest sm:px-6">候选化合物 / ID</th>
                          <th className="hidden px-6 py-3 text-[9px] font-black text-slate-400 uppercase tracking-widest md:table-cell">来源库</th>
                          <th className="px-4 py-3 text-[9px] font-black text-slate-400 uppercase tracking-widest text-center sm:px-6">Vina 对接评分</th>
                          <th className="hidden px-6 py-3 text-[9px] font-black text-slate-400 uppercase tracking-widest md:table-cell">数据来源</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-50">
                        {displayedCandidates.length === 0 ? (
                           <tr>
                             <td colSpan={4} className="px-6 py-8 text-center text-xs text-slate-400 italic">
                               无符合筛选条件的候选化合物
                             </td>
                           </tr>
                        ) : (
                          displayedCandidates.map((c) => (
                            <tr 
                              key={c.id} 
                              onClick={() => setSelectedCandidate(c)}
                              className={`group cursor-pointer transition-all ${selectedCandidate?.id === c.id ? 'bg-blue-50/50' : 'hover:bg-slate-50'}`}
                            >
                              <td className="px-4 py-3.5 sm:px-6">
                                <div className="flex items-center gap-3">
                                  <div className={`w-1.5 h-8 rounded-full transition-all ${selectedCandidate?.id === c.id ? 'bg-blue-600 scale-y-100' : 'bg-slate-200 scale-y-50'}`} />
                                  <div>
                                    <p className="text-xs font-black text-slate-800 group-hover:text-blue-600 transition-colors">{c.name}</p>
                                    <p className="text-[9px] text-slate-400 font-mono mt-0.5">
                                      {c.id}
                                      <span className="md:hidden"> · {c.source}</span>
                                    </p>
                                  </div>
                                </div>
                              </td>
                              <td className="hidden px-6 py-3.5 md:table-cell">
                                 <span className={`px-2 py-0.5 rounded text-[9px] font-black border ${DATABASES.find(d => d.name === c.source)?.color || 'bg-slate-100'} border-black/5`}>
                                    {c.source}
                                 </span>
                              </td>
                              <td className="px-4 py-3.5 sm:px-6">
                                <div className="flex flex-col items-center">
                                  <span className="text-xs font-black text-blue-600">{c.affinityScore.toFixed(2)}</span>
                                  <div className="w-10 h-1 bg-slate-100 rounded-full mt-1 overflow-hidden">
                                    <div className="h-full bg-blue-600 rounded-full" style={{ width: `${Math.min(100, Math.abs(c.affinityScore) * 8)}%` }} />
                                  </div>
                                </div>
                              </td>
                              <td className="hidden px-6 py-3.5 md:table-cell">
                                 <div className="flex items-center gap-1.5">
                                    {c.cid ? (
                                      <span className="flex items-center gap-1 px-1.5 py-0.5 bg-green-50 text-green-600 border border-green-100 rounded text-[9px] font-bold">
                                        <CheckCircle2 size={10} /> PubChem 理化性质
                                      </span>
                                    ) : (
                                      <span className="flex items-center gap-1 px-1.5 py-0.5 bg-blue-50 text-blue-600 border border-blue-100 rounded text-[9px] font-bold">
                                        <Database size={10} /> ChEMBL 实验活性
                                      </span>
                                    )}
                                 </div>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* 分子深度分析 (雷达图) */}
                <div className="xl:col-span-4 space-y-6">
                  <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-sm h-full flex flex-col">
                    <h3 className="text-xs font-black text-slate-400 uppercase tracking-widest mb-4 flex items-center gap-2">
                       <Microscope size={12} /> 分子理化性质与类药性
                    </h3>
                    
                    {selectedCandidate && selectedCandidate.properties ? (
                      <div className="flex-1 flex flex-col">
                        <div className="text-center mb-4">
                           <h4 className="text-lg font-black text-slate-900">{selectedCandidate.name}</h4>
                           <div className="flex justify-center items-center gap-2 mt-0.5">
                             <p className="text-[10px] text-slate-400">Lipinski's Rule of Five</p>
                             {selectedCandidate.cid && (
                               <span className="text-[9px] px-1 bg-blue-100 text-blue-700 rounded font-bold">PubChem 理化性质</span>
                             )}
                           </div>
                        </div>

                        <div className="h-48 w-full">
                           <ResponsiveContainer width="100%" height="100%">
                              <RadarChart cx="50%" cy="50%" outerRadius="75%" data={radarData}>
                                <PolarGrid stroke="#e2e8f0" />
                                <PolarAngleAxis dataKey="subject" tick={{ fill: '#94a3b8', fontSize: 9, fontWeight: 'bold' }} />
                                <PolarRadiusAxis angle={30} domain={[0, 100]} tick={false} axisLine={false} />
                                <Radar
                                  name={selectedCandidate.name}
                                  dataKey="A"
                                  stroke="#2563eb"
                                  fill="#3b82f6"
                                  fillOpacity={0.4}
                                />
                                <Tooltip />
                              </RadarChart>
                           </ResponsiveContainer>
                        </div>

                        <div className="grid grid-cols-2 gap-2 mt-4">
                           {[
                             { label: 'MolWt', val: selectedCandidate.properties.mw?.toFixed(1) || 'N/A', unit: 'Da' },
                             { label: 'LogP', val: selectedCandidate.properties.logP?.toFixed(2) || 'N/A', unit: '' },
                             { label: 'HBD', val: selectedCandidate.properties.hbd ?? 'N/A', unit: '' },
                             { label: 'TPSA', val: selectedCandidate.properties.tpsa?.toFixed(1) || 'N/A', unit: 'Å²' }
                           ].map(item => (
                             <div key={item.label} className="p-2 bg-slate-50 rounded-xl border border-slate-100">
                                <p className="text-[9px] font-bold text-slate-400 uppercase">{item.label}</p>
                                <p className="text-xs font-black text-slate-700">{item.val} <span className="text-[9px] font-normal text-slate-400">{item.unit}</span></p>
                             </div>
                           ))}
                        </div>

                        <div className="mt-6 space-y-3 border-t border-slate-100 pt-4">
                           <div>
                             <p className="text-[9px] font-bold uppercase tracking-widest text-emerald-700">ChEMBL 实验活性</p>
                             <p className="mt-1 text-[10px] leading-relaxed text-slate-600">
                               {formatActivityEvidence(selectedCandidate)}
                             </p>
                           </div>
                           <div>
                             <p className="text-[9px] font-bold uppercase tracking-widest text-blue-700">AutoDock Vina 对接预测</p>
                             <p className="mt-1 text-[10px] leading-relaxed text-slate-600">
                               {formatDockingEvidence(selectedCandidate)}
                             </p>
                           </div>
                           <div>
                             <p className="flex items-center gap-1.5 text-[9px] font-bold uppercase tracking-widest text-slate-400"><Zap size={10}/> 计算解释</p>
                             <p className="mt-1 line-clamp-3 text-[10px] leading-relaxed text-slate-600">
                               {selectedCandidate.evidence}
                             </p>
                           </div>
                        </div>
                      </div>
                    ) : (
                      <div className="flex-1 flex items-center justify-center text-slate-300 text-xs italic">选择一个分子查看详尽分析</div>
                    )}
                  </div>
                </div>

              </div>

            </div>
          ) : (
            <div className="min-h-[60vh] flex flex-col items-center justify-center space-y-12 animate-in fade-in zoom-in duration-1000">
               <div className="relative">
                  <div className="absolute -inset-10 bg-blue-100/50 rounded-full blur-3xl animate-pulse" />
                  <div className="relative w-24 h-24 gene-gradient rounded-[2rem] flex items-center justify-center text-white shadow-2xl">
                     <Dna size={48} className="animate-spin-slow" />
                  </div>
               </div>
               <div className="max-w-4xl space-y-4 text-center">
                  <h2 className="max-w-4xl text-[30px] font-black leading-tight tracking-tight text-slate-900 sm:text-3xl lg:text-4xl">
                    <span className="block sm:inline">从靶标证据到候选化合物</span>
                    <span className="block sm:inline">的可复现评估</span>
                  </h2>
                  <p className="mx-auto max-w-2xl text-slate-500 font-medium leading-relaxed">
                    方舟智药整合 UniProt、RCSB PDB/AlphaFold DB、ChEMBL、PubChem 与 AutoDock Vina，生成可追溯的计算筛选证据与候选化合物分析报告。
                  </p>
               </div>
               
               <div className="grid w-full grid-cols-1 gap-4 sm:grid-cols-3 sm:gap-8">
                  {[
                    { icon: <Database />, title: '公共数据联动', desc: 'UniProt、RCSB、ChEMBL 与 PubChem 实时接口' },
                    { icon: <Cpu />, title: '本地可复现计算', desc: '口袋检测与 AutoDock Vina 对接均保留原始文件' },
                    { icon: <ShieldCheck />, title: '结果边界清晰', desc: '区分实验测定活性、理化性质与计算对接评分' }
                  ].map((item, i) => (
                    <div key={i} className="bg-white p-6 rounded-3xl border border-slate-200 text-center space-y-3 shadow-sm hover:shadow-md transition-shadow">
                       <div className="w-10 h-10 bg-blue-50 text-blue-600 rounded-xl flex items-center justify-center mx-auto">{item.icon}</div>
                       <h4 className="font-bold text-sm text-slate-900">{item.title}</h4>
                       <p className="text-xs text-slate-400 leading-relaxed">{item.desc}</p>
                    </div>
                  ))}
               </div>
            </div>
          )}
        </main>
      </div>

      <footer className="mt-12 border-t border-slate-200 bg-white py-10">
        <div className="max-w-[1600px] mx-auto px-6 flex flex-col md:flex-row items-center justify-between gap-8">
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center gap-2">
              <div className="w-5 h-5 gene-gradient rounded flex items-center justify-center text-white text-[9px] font-black">A</div>
              <span className="font-black text-slate-900 tracking-tighter text-sm">ARK DISCOVERY</span>
            </div>
            <p className="text-[9px] font-bold text-slate-400 uppercase tracking-widest">© 2026 方舟智药项目组 • Scientific Research Only</p>
          </div>
          <div className="flex gap-12">
            <div className="space-y-2">
              <p className="text-[9px] font-black text-slate-900 uppercase tracking-widest">Resources</p>
              <div className="flex flex-col gap-1.5">
                <a href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer" className="text-[10px] font-bold text-slate-400 hover:text-blue-600 transition-colors">API Documentation</a>
                <a href="/api/health" target="_blank" rel="noreferrer" className="text-[10px] font-bold text-slate-400 hover:text-blue-600 transition-colors">Backend Health</a>
              </div>
            </div>
            <div className="space-y-2">
              <p className="text-[9px] font-black text-slate-900 uppercase tracking-widest">Support</p>
              <div className="flex flex-col gap-1.5">
                <a href="https://github.com/forlilab/AutoDock-Vina" target="_blank" rel="noreferrer" className="text-[10px] font-bold text-slate-400 hover:text-blue-600 transition-colors">AutoDock Vina</a>
                <a href="https://github.com/discngine/fpocket" target="_blank" rel="noreferrer" className="text-[10px] font-bold text-slate-400 hover:text-blue-600 transition-colors">fpocket</a>
              </div>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
};

export default App;

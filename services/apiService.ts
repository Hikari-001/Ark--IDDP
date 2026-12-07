import type { AnalysisResult } from '../types';

type JobStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
type PipelineStep =
  | 'IDLE'
  | 'TARGET_VALIDATION'
  | 'STRUCTURE_PREDICTION'
  | 'POCKET_ANALYSIS'
  | 'VIRTUAL_SCREENING'
  | 'VISUAL_VALIDATION'
  | 'COMPLETED';

export interface JobSnapshot {
  job_id: string;
  status: JobStatus;
  step: PipelineStep;
  progress: number;
  logs: string[];
  error?: string;
  result?: AnalysisResult;
}

export interface HealthSnapshot {
  status: string;
  deepseek_configured: boolean;
  tools: Record<string, string | null>;
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

async function readJson<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = payload?.detail || payload?.error || response.statusText;
    throw new Error(`${response.status}: ${detail}`);
  }
  return payload as T;
}

export async function startAnalysis(
  geneSymbol: string,
  preferredPdbId?: string,
): Promise<JobSnapshot> {
  const response = await fetch(`${API_BASE}/api/pipeline`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      gene_symbol: geneSymbol,
      preferred_pdb_id: preferredPdbId || null,
    }),
  });
  return readJson<JobSnapshot>(response);
}

export async function getAnalysisJob(jobId: string): Promise<JobSnapshot> {
  const response = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}`, {
    cache: 'no-store',
  });
  return readJson<JobSnapshot>(response);
}

export async function listAnalysisJobs(limit = 20): Promise<JobSnapshot[]> {
  const response = await fetch(`${API_BASE}/api/jobs?limit=${limit}`, {
    cache: 'no-store',
  });
  return readJson<JobSnapshot[]>(response);
}

export async function getHealth(): Promise<HealthSnapshot> {
  const response = await fetch(`${API_BASE}/api/health`, {
    cache: 'no-store',
  });
  return readJson<HealthSnapshot>(response);
}

export async function runAnalysis(
  geneSymbol: string,
  onUpdate: (snapshot: JobSnapshot) => void,
  preferredPdbId?: string,
  onJobStarted?: (jobId: string) => void,
): Promise<AnalysisResult> {
  let job = await startAnalysis(geneSymbol, preferredPdbId);
  onJobStarted?.(job.job_id);
  onUpdate(job);

  const deadline = Date.now() + 20 * 60 * 1000;
  while (Date.now() < deadline) {
    if (job.status === 'completed' && job.result) {
      return job.result;
    }
    if (job.status === 'failed') {
      throw new Error(job.error || '分析任务失败，请检查后端日志');
    }
    if (job.status === 'cancelled') {
      throw new Error('任务已取消');
    }
    await new Promise((resolve) => window.setTimeout(resolve, 1200));
    job = await getAnalysisJob(job.job_id);
    onUpdate(job);
  }
  throw new Error('分析任务超过 20 分钟仍未完成');
}

export async function cancelAnalysis(jobId: string): Promise<JobSnapshot> {
  const response = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: 'POST',
  });
  return readJson<JobSnapshot>(response);
}

export async function deleteAnalysisJob(jobId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}`, {
    method: 'DELETE',
  });
  if (!response.ok && response.status !== 404) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.detail || response.statusText);
  }
}

export function reportUrl(result: AnalysisResult): string | null {
  return result.reportUrl ? `${API_BASE}${result.reportUrl}` : null;
}

export function csvUrl(result: AnalysisResult): string | null {
  if (!result.jobId) return null;
  return `${API_BASE}/api/jobs/${encodeURIComponent(result.jobId)}/results.csv`;
}

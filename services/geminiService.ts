
import { GoogleGenAI, Type } from "@google/genai";
import { AnalysisStep, GeneInfo, DrugCandidate } from "../types";

// Safety check for API Key
if (!process.env.API_KEY) {
  console.error("Critical Error: API_KEY is missing in process.env. The GoogleGenAI client will likely fail.");
}

const ai = new GoogleGenAI({ apiKey: process.env.API_KEY });

// --- UniProt API ---
async function fetchUniProt(geneSymbol: string) {
  try {
    const res = await fetch(`https://rest.uniprot.org/uniprotkb/search?query=gene_exact:${geneSymbol}+AND+organism_id:9606&format=json&size=1`);
    if (!res.ok) return null;
    const json = await res.json();
    if (!json.results || json.results.length === 0) return null;
    
    const entry = json.results[0];
    const pdbRef = entry.uniProtKBCrossReferences?.find((x: any) => x.database === 'PDB');
    
    return {
      uniprotId: entry.primaryAccession,
      fullName: entry.proteinDescription?.recommendedName?.fullName?.value || entry.proteinDescription?.submissionNames?.[0]?.fullName?.value,
      description: entry.comments?.find((c: any) => c.commentType === 'FUNCTION')?.texts?.[0]?.value,
      pdbId: pdbRef?.id
    };
  } catch (e) {
    console.warn("UniProt API Error:", e);
    return null;
  }
}

// --- PubChem API ---
async function fetchPubChemProperties(compoundName: string) {
  try {
    // PubChem PUG REST API
    // 1. Search for CID by name
    const cidRes = await fetch(`https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/${encodeURIComponent(compoundName)}/cids/JSON`);
    if (!cidRes.ok) return null;
    const cidJson = await cidRes.json();
    const cid = cidJson.IdentifierList?.CID?.[0];
    
    if (!cid) return null;

    // 2. Fetch properties by CID
    const propsRes = await fetch(`https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/${cid}/property/MolecularWeight,XLogP,HBondDonorCount,HBondAcceptorCount,TPSA/JSON`);
    if (!propsRes.ok) return null;
    const propsJson = await propsRes.json();
    const props = propsJson.PropertyTable?.Properties?.[0];

    if (!props) return null;

    return {
      mw: parseFloat(props.MolecularWeight),
      logP: parseFloat(props.XLogP) || 0, // XLogP sometimes missing
      hbd: props.HBondDonorCount,
      hba: props.HBondAcceptorCount,
      tpsa: parseFloat(props.TPSA)
    };

  } catch (e) {
    console.warn(`PubChem API Error for ${compoundName}:`, e);
    return null;
  }
}

export async function analyzeGene(geneSymbol: string): Promise<{ gene: GeneInfo; summary: string; pdbId?: string }> {
  // Hard check for API Key before starting analysis
  if (!process.env.API_KEY) {
    throw new Error("API Key 未配置。请在 Vercel 项目设置中添加环境变量 API_KEY。");
  }

  // 1. Parallel Execution: Fetch Real Data & Run AI Analysis
  const [realData, aiResponse] = await Promise.all([
    fetchUniProt(geneSymbol),
    ai.models.generateContent({
      model: "gemini-3-flash-preview",
      contents: `分析人类基因 ${geneSymbol}。提供主要关联的疾病(diseaseAssociation)和作为药物靶点潜力的简短总结(summary)。
      同时，作为备用数据，请生成: 基因全名(fullName), UniProt ID, 描述(description)。`,
      config: {
        responseMimeType: "application/json",
        responseSchema: {
          type: Type.OBJECT,
          properties: {
            symbol: { type: Type.STRING },
            uniprotId: { type: Type.STRING },
            fullName: { type: Type.STRING },
            description: { type: Type.STRING },
            diseaseAssociation: { type: Type.ARRAY, items: { type: Type.STRING } },
            summary: { type: Type.STRING, description: "关于该基因作为药物靶点潜力的简短总结" }
          },
          required: ["symbol", "fullName", "description", "diseaseAssociation", "summary"]
        }
      }
    })
  ]);

  const aiData = JSON.parse(aiResponse.text);

  // 2. Merge Data (Real API data takes precedence over AI hallucination)
  const safeFullName = realData?.fullName || aiData.fullName || "Unknown Gene";
  const safeDescription = realData?.description ? (realData.description.slice(0, 300) + (realData.description.length > 300 ? "..." : "")) : (aiData.description || "No description available.");

  return {
    gene: {
      symbol: (aiData.symbol || geneSymbol).toUpperCase(),
      uniprotId: realData?.uniprotId || aiData.uniprotId || "",
      fullName: safeFullName,
      description: safeDescription,
      diseaseAssociation: aiData.diseaseAssociation || []
    },
    summary: aiData.summary || "No summary available.",
    pdbId: realData?.pdbId
  };
}

export async function screenCompounds(geneSymbol: string, proteinStructure: string): Promise<DrugCandidate[]> {
  // 1. Ask AI to suggest potential drugs
  const response = await ai.models.generateContent({
    model: "gemini-3-flash-preview",
    contents: `基于靶点 ${geneSymbol} 的结构特征，推荐 5-8 个具有强效潜力的已知抑制剂、药物或前沿活性化合物。
    严格返回 JSON 数组。
    亲和力评分(affinityScore)应体现高亲和力，通常在 -9.5 至 -14.0 kcal/mol 之间。不要生成低分值。
    只需提供名称和简短的推荐理由(evidence)。
    注意：不需要生成理化属性(properties)，因为我们将从 PubChem 获取真实数据。
    默认来源(source)为 'PubChem'。`,
    config: {
      responseMimeType: "application/json",
      responseSchema: {
        type: Type.ARRAY,
        items: {
          type: Type.OBJECT,
          properties: {
            id: { type: Type.STRING },
            name: { type: Type.STRING },
            source: { type: Type.STRING, enum: ['DrugBank', 'ChEMBL', 'ZINC', 'PubChem', 'TCMSP'] },
            affinityScore: { type: Type.NUMBER },
            evidence: { type: Type.STRING }
          },
          required: ["id", "name", "source", "affinityScore", "evidence"]
        }
      }
    }
  });

  const aiCandidates = JSON.parse(response.text) as Partial<DrugCandidate>[];

  // 2. Hydrate with Real PubChem Data
  const enrichedCandidates = await Promise.all(aiCandidates.map(async (c) => {
    // FIX: Check for undefined name
    const candidateName = c.name;
    
    if (!candidateName) {
        // Return original if no name to search
        return c as DrugCandidate;
    }

    // FIX: Explicitly cast to string to satisfy TypeScript
    // We already checked !candidateName above, so this is safe.
    const realProps = await fetchPubChemProperties(candidateName as string);
    
    // If PubChem found it, use real props. If not, fallback to AI hallucinated defaults (or 0s)
    const properties = realProps || {
      mw: 0,
      logP: 0,
      hbd: 0,
      hba: 0,
      tpsa: 0
    };

    return {
      ...c,
      id: c.id || `CID-${Math.floor(Math.random() * 10000)}`, // Fallback ID if AI didn't give one
      properties,
      // Mark as Verified if we got real data
      similarity: realProps ? 0.99 : 0.5 
    } as DrugCandidate;
  }));

  return enrichedCandidates;
}

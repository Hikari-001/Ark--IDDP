
export enum AnalysisStep {
  IDLE = 'IDLE',
  TARGET_VALIDATION = 'TARGET_VALIDATION',
  STRUCTURE_PREDICTION = 'STRUCTURE_PREDICTION',
  POCKET_ANALYSIS = 'POCKET_ANALYSIS',
  VIRTUAL_SCREENING = 'VIRTUAL_SCREENING',
  VISUAL_VALIDATION = 'VISUAL_VALIDATION',
  COMPLETED = 'COMPLETED'
}

export interface GeneInfo {
  symbol: string;
  uniprotId?: string;
  fullName: string;
  description: string;
  diseaseAssociation: string[];
}

export interface DrugCandidateProperties {
  mw: number;
  logP: number;
  hbd: number;
  hba: number;
  tpsa: number;
}

export interface DrugCandidate {
  id: string;
  name: string;
  source: 'DrugBank' | 'ChEMBL' | 'ZINC' | 'PubChem' | 'TCMSP';
  affinityScore: number; // e.g., -9.2 kcal/mol
  similarity: number;
  type: string;
  evidence: string;
  properties: DrugCandidateProperties;
}

export interface AnalysisResult {
  gene: GeneInfo;
  pockets: string[];
  candidates: DrugCandidate[];
  summary: string;
  structureUrl?: string;
  timestamp?: number;
  pdbId?: string;
}

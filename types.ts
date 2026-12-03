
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
  uniprot_id?: string;
  fullName: string;
  full_name?: string;
  description: string;
  diseaseAssociation: string[];
  disease_association?: string[];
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
  activityEvidence?: string;
  dockingEvidence?: string;
  properties: DrugCandidateProperties;
  cid?: string;
  imageUrl?: string;
  chemblId?: string;
  smiles?: string;
  pchemblValue?: number;
  standardValue?: number;
  standardUnits?: string;
  standardType?: string;
  vinaLog?: string;
}

export interface PocketInfo {
  id: string;
  name: string;
  description: string;
  center: [number, number, number];
  size: [number, number, number];
  score?: number;
  probability?: number;
  volume?: number;
  druggability?: number;
  residues: string[];
  detector: string;
}

export interface ValidationReport {
  status: string;
  ligandName?: string;
  vinaScore?: number;
  rmsd?: number;
  passed: boolean;
  notes: string;
}

export interface AnalysisResult {
  gene: GeneInfo;
  pockets: string[];
  pocketDetails?: PocketInfo[];
  candidates: DrugCandidate[];
  summary: string;
  structureUrl?: string;
  timestamp?: number;
  pdbId?: string;
  reportUrl?: string;
  reportMarkdown?: string;
  jobId?: string;
  aiMode?: string;
  pipelineVersion?: string;
  provenance?: Record<string, string>;
  validation?: ValidationReport;
  complexStructureUrl?: string;
  structureScore?: number;
  structureReason?: string;
  hasCocrystal?: boolean;
}

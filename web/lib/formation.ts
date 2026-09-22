// Labels describe the evidence present in the data, not a stronger legal or
// operational claim. Keep this module free of server imports so client UI
// components can use the same stage vocabulary safely.
export type FormationStage =
  | "EARLY_SIGNALS"
  | "TEAM_FORMING"
  | "COMPANY_NAMED";

export const FORMATION_STAGE_LABELS: Record<FormationStage, string> = {
  EARLY_SIGNALS: "EARLY SIGNALS",
  TEAM_FORMING: "TEAM FORMING",
  COMPANY_NAMED: "COMPANY NAMED",
};

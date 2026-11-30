import type { IntelSummary, LibraryPage } from "./api/client.gen";

export type IntelSlice = "all" | "model" | "agent" | "hardware" | "vc" | "opinion" | "paper" | "benchmark" | "media";
export const slices: IntelSlice[] = ["all", "model", "agent", "hardware", "vc", "opinion", "paper", "benchmark", "media"];
export type IntelEvidence = { url: string; quote: string; locator: string };
export type IntelItem = IntelSummary & {
  key_points: string[];
  why_it_matters: string;
  source_language: string;
  verification_status: string;
  sources: { url: string; language: string; role: string }[];
  evidence: IntelEvidence[];
  ranking?: { rank: number; name: string; desc: string; url: string; score?: number | string; unit?: string }[];
};

export function libraryItems(page: LibraryPage): IntelSummary[] {
  if (!Array.isArray(page.items)) throw new Error("library_response_invalid");
  return page.items.map((value) => {
    if (!value || typeof value !== "object") throw new Error("library_item_invalid");
    const item = value as IntelSummary;
    if (![item.item_id, item.title, item.date, item.summary, item.org_or_author].every((v) => typeof v === "string")) {
      throw new Error("library_item_invalid");
    }
    return item;
  });
}

export function detailItem(value: Record<string, unknown>): IntelItem {
  const item = value as IntelItem;
  if (!item.item_id || !item.title || !Array.isArray(item.key_points) || !Array.isArray(item.evidence)) {
    throw new Error("detail_response_invalid");
  }
  return item;
}

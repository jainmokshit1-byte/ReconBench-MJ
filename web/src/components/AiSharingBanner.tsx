import { useEffect, useState } from "react";
import { FileText, ScanText, ShieldCheck, Sparkles } from "lucide-react";

import { getAiSharingSummary } from "../api/ai";
import type { AiSharingSummary } from "../api/ai";

const providerNames: Record<string, string> = { gemini: "Google Gemini" };

/** Page reading: the selected reader. The company server has its own gate. */
function pageReadingText(summary: AiSharingSummary): string | null {
  const model = summary.page_reader_model ? ` (${summary.page_reader_model})` : "";
  if (summary.page_reader === "vllm") {
    return summary.vllm_calls === "disabled"
      ? "Page reading by the company vLLM server is disabled on this deployment."
      : `Page reading: masked page images are read by Qwen${model} on the company vLLM server; they do not leave the company network.`;
  }
  if (summary.page_reader === "gemini") {
    return summary.external_calls === "enabled"
      ? `Page reading: masked page images are sent to Google Gemini${model}.`
      : "Page reading by Google Gemini is disabled on this deployment.";
  }
  return null;
}

/** Text assist (item match, PO re-rank, vendor opinion): the workspace's Gemini model. */
function textAssistText(summary: AiSharingSummary): string {
  if (summary.external_calls === "disabled") {
    return "Text assist: external calls are disabled on this deployment, so no document text is sent.";
  }
  if (summary.external_calls === "synthetic_only") {
    return "Text assist: limited to built-in synthetic test fixtures; uploaded documents are not sent.";
  }
  const provider = summary.provider ? providerNames[summary.provider] ?? summary.provider : "the AI provider";
  const model = summary.model ? ` (${summary.model})` : "";
  return `Text assist: eligible document text is redacted and sent to ${provider}${model}.`;
}

/** Shown on review screens whenever AI Assist is on; nothing is shown in rules-only mode. */
export function AiSharingBanner() {
  const [summary, setSummary] = useState<AiSharingSummary | null>(null);

  useEffect(() => {
    let active = true;
    getAiSharingSummary()
      .then((value) => { if (active) setSummary(value); })
      .catch(() => { if (active) setSummary(null); });
    return () => { active = false; };
  }, []);

  if (!summary || summary.mode === "rules_only") return null;
  const pageReading = pageReadingText(summary);
  return (
    <div className="ai-sharing-banner" role="note" aria-label="AI external sharing notice">
      <div className="ai-sharing-head">
        <span className="ai-sharing-icon"><Sparkles size={16} aria-hidden="true" /></span>
        <strong>AI Assist is on: {summary.mode_label}</strong>
        {summary.status.label ? <span className="ai-sharing-status"><span className="ai-sharing-dot" aria-hidden="true" />{summary.status.label}</span> : null}
      </div>
      <ul className="ai-sharing-rows">
        {pageReading ? <li><ScanText size={15} aria-hidden="true" /><span>{pageReading}</span></li> : null}
        <li><FileText size={15} aria-hidden="true" /><span>{textAssistText(summary)}</span></li>
        <li className="ai-sharing-note"><ShieldCheck size={15} aria-hidden="true" /><span>AI output is advisory; nothing changes a document, link or verdict until a person confirms it.</span></li>
      </ul>
    </div>
  );
}

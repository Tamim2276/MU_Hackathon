import { ShieldAlert } from "lucide-react";

/**
 * Text that came from the monitored system (commit messages, log lines, span attributes). It is shown as
 * plain data — React escapes it, it is never parsed as HTML, links or instructions — and is labelled so.
 * `flagged` marks text in which an injection pattern was detected (scenario Q).
 */
export function UntrustedText({
  text,
  source,
  flagged = false,
}: {
  text: string | null | undefined;
  source: string;
  flagged?: boolean;
}) {
  return (
    <figure className="flex flex-col gap-1">
      <figcaption className="flex flex-wrap items-center gap-2 text-xs text-slate-700">
        <span className="label-caps">
          {source} · untrusted text, shown as data
        </span>
        {flagged && (
          <span
            role="status"
            className="inline-flex items-center gap-1 rounded-full border border-red-700 bg-red-50 px-2 py-0.5 font-semibold text-red-800"
          >
            <ShieldAlert aria-hidden className="h-3.5 w-3.5" />
            injection attempt flagged — ignored
          </span>
        )}
      </figcaption>
      <pre
        data-untrusted="true"
        className={`overflow-x-auto rounded-md border px-3 py-2 font-mono text-sm whitespace-pre-wrap break-words text-slate-900 ${
          flagged ? "border-red-700 bg-red-50" : "border-slate-300 bg-slate-50"
        }`}
      >
        {text ?? "(empty)"}
      </pre>
    </figure>
  );
}

import { useMutation } from "@tanstack/react-query";
import { FileDown } from "lucide-react";
import { useEffect, useState } from "react";

import { api, errorText } from "../../api/client";
import { useJob } from "../../api/hooks";
import { Button } from "../../components/ui/Button";
import { useToast } from "../../components/ui/Toast";

/** Asks the worker for a PDF status report of the run, waits for it, then downloads it. */
export function RunReportButton({ runId }: { runId: string }) {
  const toast = useToast();
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId);
  const start = useMutation({
    mutationFn: () =>
      api<{ job_id: string }>(`/runs/${runId}/report`, { method: "POST" }),
    onSuccess: (r) => setJobId(r.job_id),
    onError: (e) => toast(errorText(e), "error"),
  });

  const status = job.data?.status;
  useEffect(() => {
    if (!jobId) return;
    if (status === "done") {
      window.location.assign(`/api/v1/jobs/${jobId}/download`);
      setJobId(null);
    } else if (status === "failed") {
      toast(job.data?.error ?? "The PDF couldn't be created.", "error");
      setJobId(null);
    }
  }, [jobId, status, job.data?.error, toast]);

  const busy = start.isPending || !!jobId;
  return (
    <Button
      variant="secondary"
      loading={busy}
      disabled={busy}
      onClick={() => start.mutate()}
      title="Download a PDF status report of this run"
    >
      {!busy && <FileDown className="size-4" />}
      {busy ? "Preparing PDF…" : "PDF"}
    </Button>
  );
}

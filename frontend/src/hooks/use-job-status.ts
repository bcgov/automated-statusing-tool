import { useEffect, useState } from "react";

type JobStatus =
  | "Queued"
  | "Processing"
  | "Publishing"
  | "Completed"
  | "Failed";

interface Job {
  job_id: string;
  status: JobStatus;
  error?: string | null;
}

export function useJobStatus(jobId: string | null) {
  const [job, setJob] = useState<Job | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);

  useEffect(() => {
    if (!jobId) {
      setJob(null);
      setPollError(null);
      return;
    }

    let cancelled = false;
    let timeoutId: ReturnType<typeof setTimeout>;

    const poll = async () => {
      try {
        const response = await fetch(`/api/jobs/${jobId}`);

        if (!response.ok) {
          throw new Error(`Status request failed: ${response.status}`);
        }

        const data: Job = await response.json();

        if (cancelled) return;

        setJob(data);
        setPollError(null);

        if (data.status === "Completed" || data.status === "Failed") {
          return;
        }
      } catch (error) {
        if (cancelled) return;

        setPollError(
          error instanceof Error ? error.message : "Unable to retrieve job status"
        );
      }

      if (!cancelled) {
        timeoutId = setTimeout(poll, 2000);
      }
    };

    poll();

    return () => {
      cancelled = true;
      clearTimeout(timeoutId);
    };
  }, [jobId]);

  return { job, pollError };
}
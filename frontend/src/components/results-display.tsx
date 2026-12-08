
import { useEffect, useRef, useState } from "react";
import type { FC } from "react";
import type { JobPayload } from "../types/results";
import { useJobStatus } from "../hooks/use-job-status";
import { formatDateTime, roundToTwo, toSentenceCase } from "../utils/formatters";

import "./results-display.scss";

interface ResultsWindowProps {
  jobId: string | null;
}

const ResultsWindow: FC<ResultsWindowProps> = ({ jobId }) => {
  const resultsDialogRef = useRef<HTMLDialogElement | null>(null);

  const [selectedJob, setSelectedJob] = useState<JobPayload | null>(null);
  const [displayResults, setDisplayResults] = useState<JobPayload[]>([]);
  const [resultsError, setResultsError] = useState<string | null>(null);
  const [isLoadingResults, setIsLoadingResults] = useState(false);

  const { job, pollError } = useJobStatus(jobId);

  // Fetch actual job results once the submitted job completes.
  useEffect(() => {
    if (!jobId || job?.status !== "Completed") return;

    let cancelled = false;

    async function fetchResults() {
      setIsLoadingResults(true);
      setResultsError(null);

      try {
        const response = await fetch(`/api/jobs/${jobId}/results`);

        if (!response.ok) {
          throw new Error(`Failed to retrieve results (${response.status})`);
        }

        const results: JobPayload = await response.json();

        if (!cancelled && results) {
          setDisplayResults([results]);
        }
      } catch (error) {
        if (!cancelled) {
          const message =
            error instanceof Error ? error.message : String(error);

          setResultsError(message);
          console.error("Unable to fetch job results:", error);
        }
      } finally {
        if (!cancelled) {
          setIsLoadingResults(false);
        }
      }
    }

    fetchResults();

    return () => {
      cancelled = true;
    };
  }, [jobId, job?.status]);

  // Nothing to display until a job has been submitted.
  if (!jobId) return null;

  return (
    <section
      className="results-container"
      aria-label="Job details"
      aria-live="polite"
    >
      {/* Submitted job status */}
      <h2>Analysis Status</h2>

      {!job && !pollError && (
        <p>Retrieving job status...</p>
      )}

      {pollError && (
        <p className="results-error" role="alert">
          Unable to refresh job status: {pollError}. Retrying...
        </p>
      )}

      {job && (
        <>
          <p>
            <strong>Job ID:</strong> {job.job_id}
          </p>

          <p>
            <strong>Status:</strong> {job.status}
          </p>

          {job.status === "Queued" && (
            <p>Your job is waiting to be processed.</p>
          )}

          {job.status === "Processing" && (
            <p>Your analysis is running. This may take a few minutes.</p>
          )}

          {job.status === "Publishing" && (
            <p>Your results are being published.</p>
          )}

          {job.status === "Completed" && (
            <p>Your analysis completed successfully.</p>
          )}

          {job.status === "Failed" && (
            <p className="results-error" role="alert">
              Analysis failed: {job.error ?? "Unknown error"}
            </p>
          )}
        </>
      )}

      {/* Results loading and error messages */}
      {isLoadingResults && (
        <p>Loading analysis results...</p>
      )}

      {resultsError && (
        <p className="results-error" role="alert">
          Unable to retrieve job results: {resultsError}
        </p>
      )}

      {/* Results */}
      {displayResults.length > 0 && (
        <>
          <h2>Job Results</h2>

          <ul className="results-list">
            {displayResults.map((result) => (
              <li key={result.job_id}>
                <strong>Job ID:</strong>{" "}
                <button
                  type="button"
                  className="link-button"
                  onClick={() => {
                    setSelectedJob(result);
                    resultsDialogRef.current?.showModal();
                  }}
                >
                  {result.job_id}
                </button>
                <br />
                <strong>AOI ID:</strong> {result.aoi_id}
                <br />
                <strong>Status:</strong> Complete
              </li>
            ))}
          </ul>
        </>
      )}

      {/* Detailed results dialog */}
      <dialog
        ref={resultsDialogRef}
        className="results-dialog"
        aria-labelledby="results-dialog-title"
        onClick={(event) => {
          if (event.target === event.currentTarget) {
            resultsDialogRef.current?.close();
          }
        }}
      >
        {selectedJob && (
          <>
            <div className="results-dialog-header">
              <div>
                <h2 id="results-dialog-title">
                  Job ID: {selectedJob.job_id}
                </h2>

                <p>
                  <strong>AOI ID:</strong> {selectedJob.aoi_id}
                </p>

                <p>
                  <strong>Execution Time:</strong>{" "}
                  {selectedJob.execution_time ?? "N/A"}s
                </p>
              </div>

              <button
                type="button"
                onClick={() => resultsDialogRef.current?.close()}
              >
                Close
              </button>
            </div>

            <div className="results-dialog-content">
              {selectedJob.results.map((dataset) => (
                <article
                  className="result-dataset"
                  key={dataset.dataset_id}
                >
                  <h3>{dataset.dataset_name}</h3>

                  <p>
                    <strong>Dataset ID:</strong> {dataset.dataset_id}
                  </p>

                  <p>
                    <strong>Status:</strong> {dataset.status}
                  </p>

                  {dataset.error && (
                    <p className="results-error">
                      <strong>Error:</strong> {dataset.error}
                    </p>
                  )}

                  {dataset.parts.map((part) => (
                    <section
                      className="result-part"
                      key={part.aoi_part_id}
                    >
                      <h4>Part {part.part_index}</h4>

                      <p>
                        <strong>AOI Part ID:</strong> {part.aoi_part_id}
                      </p>

                      <p>
                        <strong>Part Area:</strong>{" "}
                        {roundToTwo(part.part_area_ha)} ha
                      </p>

                      <section className="result-analysis">
                        <h5>
                          {toSentenceCase(part.result.operator_type)} - Analysis Result
                        </h5>

                        <p>
                          <strong>Timestamp:</strong>{" "}
                          {formatDateTime(part.result.analysis_timestamp)}
                        </p>

                        <p>
                          <strong>Registry:</strong>{" "}
                          {part.result.registry ?? "N/A"}
                        </p>

                        <p>
                          <strong>Operator Type:</strong>{" "}
                          {part.result.operator_type}
                        </p>

                        <p>
                          <strong>Spatial Link:</strong>{" "}
                          {part.result.spatial_link ?? "N/A"}
                        </p>

                        <p>
                          <strong>Total Area:</strong>{" "}
                          {roundToTwo(part.result.total_area) ?? "N/A"}
                        </p>

                        <p>
                          <strong>Feature Count:</strong>{" "}
                          {part.result.feature_count ?? "N/A"}
                        </p>

                        <p>
                          <strong>Measure Value:</strong>{" "}
                          {roundToTwo(part.result.measure_value) ?? "N/A"}{" "}
                          {part.result.measure_unit ?? ""}
                        </p>

                        {part.result.is_adjacent !== undefined && (
                          <p>
                            <strong>Adjacent:</strong>{" "}
                            {part.result.is_adjacent === null
                              ? "N/A"
                              : part.result.is_adjacent
                                ? "Yes"
                                : "No"}
                          </p>
                        )}

                        <h6>Features</h6>

                        {part.result.features.length > 0 ? (
                          <table className="results-feature-table">
                            <thead>
                              <tr>
                                <th>Feature ID</th>
                                <th>Properties</th>
                                <th>Measure</th>
                              </tr>
                            </thead>

                            <tbody>
                              {part.result.features.map((feature) => (
                                <tr key={feature.feature_id}>
                                  <td>{feature.feature_id}</td>

                                  <td>
                                    {Object.entries(feature.properties).map(
                                      ([key, value]) => (
                                        <div key={key}>
                                          <strong>{key}:</strong>{" "}
                                          {String(value)}
                                        </div>
                                      )
                                    )}
                                  </td>

                                  <td>{roundToTwo(feature.measure)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        ) : (
                          <p>No features returned.</p>
                        )}
                      </section>
                    </section>
                  ))}
                </article>
              ))}
            </div>
          </>
        )}
      </dialog>
    </section>
  );
};

export { ResultsWindow };

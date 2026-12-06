import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { getModelsComparison } from "../../lib/api";
import { useAuth } from "../auth/AuthContext";

function fmtMetric(val: number | null | undefined, digits = 3): string {
  if (val === null || val === undefined || Number.isNaN(val)) {
    return "unavailable";
  }
  return val.toFixed(digits);
}

function fmtCi(ci: number[] | null | undefined): string {
  if (!ci || ci.length !== 2) {
    return "unavailable";
  }
  return `[${ci[0].toFixed(3)}, ${ci[1].toFixed(3)}]`;
}

export function ModelComparisonSection() {
  const { user } = useAuth();

  const compQuery = useQuery({
    queryKey: ["models-comparison"],
    queryFn: getModelsComparison,
    enabled: Boolean(user),
  });

  if (!user) {
    return null;
  }

  if (compQuery.isLoading) {
    return <p className="text-sm text-slate-600">Loading generated model evaluation metrics...</p>;
  }

  if (compQuery.error) {
    return (
      <div
        role="alert"
        className="rounded-xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-900"
      >
        Unable to load model comparison: {compQuery.error.message}
      </div>
    );
  }

  const data = compQuery.data;
  if (!data) {
    return null;
  }

  const taskEntries = Object.entries(data.tasks);

  return (
    <div className="space-y-6">
      {/* Explicit Role & Evidence Separation Banner */}
      <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-950">
        <p className="font-semibold">{data.separation_notice}</p>
        <p className="mt-1">
          Backend ONNX movement serving:{" "}
          <span className="font-mono font-semibold">{data.movement_serving_status}</span>
          {data.movement_serving_reason ? ` — ${data.movement_serving_reason}` : ""} · Outcome
          forecasting:{" "}
          <span className="font-mono font-semibold">{data.outcome_forecasting.status}</span> (
          {data.outcome_forecasting.reason})
        </p>
      </div>

      {/* Movement Sequence Models Section */}
      {data.movement_pipeline_status !== "evaluated" ? (
        <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold text-slate-900">
              Movement Sequence Research Models (ST-GCN, BiLSTM, Temporal Transformer &amp;
              Baseline)
            </h3>
            <span className="rounded-full border border-amber-300 bg-amber-50 px-3 py-0.5 font-mono text-xs font-semibold text-amber-900">
              {data.movement_pipeline_status}
            </span>
          </div>
          <p className="text-sm text-slate-700">
            {data.blocked_reason ??
              "Evaluated movement metrics are unavailable until dataset training scripts run."}
          </p>
          <p className="text-xs text-slate-500">
            Missing metrics remain <span className="font-mono">unavailable</span> and are never
            replaced with zero or placeholder scores.
          </p>
        </section>
      ) : (
        <section className="space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs text-slate-700 shadow-sm">
            <h3 className="text-base font-semibold text-slate-900">
              Movement Evaluation Provenance &amp; Split Metadata
            </h3>
            <div className="mt-2 grid gap-2 sm:grid-cols-4">
              <div>
                <span className="font-semibold text-slate-900">Pipeline Version:</span>{" "}
                <span className="font-mono">{data.pipeline_version ?? "unavailable"}</span>
              </div>
              <div>
                <span className="font-semibold text-slate-900">Preprocessing:</span>{" "}
                <span className="font-mono">{data.preprocessing_version ?? "unavailable"}</span>
              </div>
              <div>
                <span className="font-semibold text-slate-900">Split Protocol:</span>{" "}
                <span className="font-mono">{data.evaluation_protocol ?? "unavailable"}</span>
              </div>
              <div>
                <span className="font-semibold text-slate-900">Seed:</span>{" "}
                <span className="font-mono">{data.seed ?? "unavailable"}</span>
              </div>
            </div>
            {data.dataset_summary && (
              <p className="mt-2 text-slate-600">
                Dataset summary: {JSON.stringify(data.dataset_summary)}
              </p>
            )}
          </div>

          {taskEntries.map(([taskName, taskInfo]) => {
            const chartRows = taskInfo.models.map((m) => ({
              model: m.model_name,
              macroF1: m.macro_f1,
              accuracy: m.accuracy,
            }));

            return (
              <article
                key={taskName}
                className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-base font-semibold text-slate-900">
                      Task: <span className="font-mono">{taskName}</span>
                    </h3>
                    <p className="text-xs text-slate-500">
                      Classes: {taskInfo.classes.join(", ") || "unavailable"} · Folds:{" "}
                      {taskInfo.num_folds ?? "unavailable"}
                    </p>
                  </div>
                  <span className="rounded bg-emerald-100 px-2.5 py-0.5 font-mono text-xs font-semibold text-emerald-900">
                    {taskInfo.status}
                  </span>
                </div>

                {taskInfo.status !== "evaluated" ? (
                  <p className="text-sm text-slate-600">{taskInfo.reason ?? "Task unavailable."}</p>
                ) : (
                  <>
                    <div className="h-60 w-full" data-testid={`model-chart-${taskName}`}>
                      <ResponsiveContainer width="100%" height={230}>
                        <BarChart data={chartRows}>
                          <CartesianGrid strokeDasharray="3 3" />
                          <XAxis dataKey="model" tick={{ fontSize: 11 }} />
                          <YAxis domain={[0, 1]} tick={{ fontSize: 11 }} />
                          <Tooltip />
                          <Legend />
                          <Bar dataKey="macroF1" name="Macro F1" fill="#0369a1" />
                          <Bar dataKey="accuracy" name="Accuracy" fill="#0d9488" />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>

                    <div className="overflow-x-auto">
                      <table className="w-full border-collapse text-left text-xs">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-600">
                            <th className="py-2 pr-3">Model</th>
                            <th className="py-2 pr-3">Subjects / Windows</th>
                            <th className="py-2 pr-3">Accuracy</th>
                            <th className="py-2 pr-3">Macro F1 (95% CI)</th>
                            <th className="py-2 pr-3">ECE / AUC</th>
                            <th className="py-2 pr-3">ONNX Parity</th>
                            <th className="py-2 pr-3">Backend Latency</th>
                            <th className="py-2 pr-3">Limitations</th>
                          </tr>
                        </thead>
                        <tbody>
                          {taskInfo.models.map((m) => (
                            <tr key={m.model_name} className="border-b border-slate-100 align-top">
                              <td className="py-2 pr-3 font-mono font-semibold text-slate-900">
                                {m.model_name}
                              </td>
                              <td className="py-2 pr-3 text-slate-700">
                                {m.subject_count ?? "unavailable"} subj /{" "}
                                {m.sample_count ?? "unavailable"} win
                              </td>
                              <td className="py-2 pr-3 font-mono text-slate-800">
                                {fmtMetric(m.accuracy, 4)}
                              </td>
                              <td className="py-2 pr-3 font-mono text-slate-800">
                                {fmtMetric(m.macro_f1, 4)} {fmtCi(m.macro_f1_ci95)}
                              </td>
                              <td className="py-2 pr-3 font-mono text-slate-700">
                                ECE: {fmtMetric(m.ece, 4)} · AUC: {fmtMetric(m.macro_ovr_auc, 4)}
                              </td>
                              <td className="py-2 pr-3 font-mono text-slate-700">
                                {m.onnx_parity_passed === null
                                  ? "unavailable"
                                  : m.onnx_parity_passed
                                    ? `pass (${m.onnx_parity_max_abs_diff?.toExponential(2) ?? "ok"})`
                                    : "failed"}
                              </td>
                              <td className="py-2 pr-3 font-mono text-slate-700">
                                {m.observed_mean_latency_ms !== null
                                  ? `${m.observed_mean_latency_ms} ms (n=${m.observed_prediction_count})`
                                  : "unavailable"}
                              </td>
                              <td className="py-2 pr-3 text-slate-600">
                                {m.limitations.join(" ") || "See model protocol."}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </article>
            );
          })}
        </section>
      )}

      {/* Exploratory Static X-Ray Image Classifier (Strictly Separate Modality) */}
      <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-slate-900">
            Separate Static X-Ray Classification Baseline (Not a Movement Model)
          </h3>
          <span className="rounded bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold text-slate-800">
            {data.xray_baseline.status}
          </span>
        </div>
        {data.xray_baseline.status === "evaluated" ? (
          <div className="mt-3 space-y-2 text-xs text-slate-700">
            <p>
              Model: <span className="font-mono">{data.xray_baseline.model_id}</span> · Task:{" "}
              <span className="font-mono">{data.xray_baseline.task_name}</span> · Localization:{" "}
              <span className="font-mono">{data.xray_baseline.localization_status}</span> ·
              Subject-independent:{" "}
              <span className="font-mono">{String(data.xray_baseline.subject_independent)}</span>
            </p>
            <p className="font-mono">
              Held-out Test Accuracy: {fmtMetric(data.xray_baseline.test_accuracy, 4)} · Macro F1:{" "}
              {fmtMetric(data.xray_baseline.test_macro_f1, 4)} · ECE:{" "}
              {fmtMetric(data.xray_baseline.test_ece, 4)}
            </p>
            {data.xray_baseline.limitations.length > 0 && (
              <ul className="list-disc space-y-1 pl-5 text-slate-600">
                {data.xray_baseline.limitations.map((lim, i) => (
                  <li key={i}>{lim}</li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <p className="mt-2 text-xs text-slate-600">
            X-ray baseline metrics file (`xray_eval.json`) is unavailable.
          </p>
        )}
      </section>
    </div>
  );
}

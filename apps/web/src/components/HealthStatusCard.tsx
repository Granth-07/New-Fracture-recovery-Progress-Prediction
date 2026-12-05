import { useCallback, useEffect, useState } from "react";

import { ApiConnectionError, fetchApiHealth, getApiBaseUrl, type HealthResponse } from "../lib/api";

type LoadState =
  | { status: "loading" }
  | { status: "success"; data: HealthResponse }
  | { status: "error"; message: string; httpStatus: number | null; endpoint: string };

export function HealthStatusCard() {
  const [state, setState] = useState<LoadState>({ status: "loading" });

  const loadHealth = useCallback(async (signal?: AbortSignal) => {
    setState({ status: "loading" });
    try {
      const data = await fetchApiHealth(signal);
      setState({ status: "success", data });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        return;
      }
      if (error instanceof ApiConnectionError) {
        setState({
          status: "error",
          message: error.message,
          httpStatus: error.httpStatus,
          endpoint: error.endpoint,
        });
        return;
      }
      const message = error instanceof Error ? error.message : "Unknown error checking API health";
      setState({
        status: "error",
        message,
        httpStatus: null,
        endpoint: `${getApiBaseUrl()}/api/v1/health`,
      });
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadHealth(controller.signal);
    return () => controller.abort();
  }, [loadHealth]);

  return (
    <section
      aria-label="Backend API health status"
      className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Backend API Health</h2>
          <p className="text-xs text-slate-500">
            Live check against{" "}
            <code className="rounded bg-slate-100 px-1 py-0.5">/api/v1/health</code>
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadHealth()}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          Refresh Health
        </button>
      </div>

      {state.status === "loading" && (
        <p role="status" className="mt-4 text-sm text-slate-600">
          Checking API connectivity...
        </p>
      )}

      {state.status === "error" && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
        >
          <div className="flex flex-wrap items-center gap-2 font-semibold">
            <span>API Connection Error</span>
            {state.httpStatus !== null && (
              <span className="rounded bg-rose-200 px-2 py-0.5 text-xs font-bold text-rose-950">
                HTTP {state.httpStatus}
              </span>
            )}
          </div>
          <p className="mt-1 break-words text-rose-800">{state.message}</p>
        </div>
      )}

      {state.status === "success" && (
        <div className="mt-4 space-y-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs font-medium text-slate-500">API Status</p>
              <p className="mt-1 text-sm font-semibold text-slate-900">
                {state.data.status === "ok" ? (
                  <span className="text-emerald-700">Connected (ok)</span>
                ) : (
                  <span className="text-amber-700">Degraded</span>
                )}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs font-medium text-slate-500">Database</p>
              <p className="mt-1 text-sm font-semibold text-slate-900">
                {state.data.database.status} ({state.data.database.dialect})
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <p className="text-xs font-medium text-slate-500">Environment</p>
              <p className="mt-1 text-sm font-semibold text-slate-900">
                {state.data.environment} (v{state.data.version})
              </p>
            </div>
          </div>

          <div className="rounded-lg border border-slate-200 p-3">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Reported Capability Readiness
            </h3>
            <dl className="mt-2 grid gap-2 text-sm sm:grid-cols-3">
              <div className="flex items-center justify-between rounded bg-slate-50 px-3 py-2">
                <dt className="text-slate-700">X-ray Analysis</dt>
                <dd className="font-mono text-xs font-semibold text-amber-800">
                  {state.data.capabilities.xray_analysis}
                </dd>
              </div>
              <div className="flex items-center justify-between rounded bg-slate-50 px-3 py-2">
                <dt className="text-slate-700">Movement Models</dt>
                <dd className="font-mono text-xs font-semibold text-amber-800">
                  {state.data.capabilities.movement_analysis}
                </dd>
              </div>
              <div className="flex items-center justify-between rounded bg-slate-50 px-3 py-2">
                <dt className="text-slate-700">Outcome Forecasting</dt>
                <dd className="font-mono text-xs font-semibold text-amber-800">
                  {state.data.capabilities.outcome_forecasting}
                </dd>
              </div>
            </dl>
          </div>

          <p className="text-xs text-slate-500">
            Last verified (UTC): <span className="font-mono">{state.data.timestamp_utc}</span>
          </p>
        </div>
      )}
    </section>
  );
}

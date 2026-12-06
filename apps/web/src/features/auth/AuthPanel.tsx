import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { useAuth } from "./AuthContext";
import { formatPatientErrorMessage } from "../../lib/api";

const loginSchema = z.object({
  email: z.string().email("Enter a valid email address."),
  password: z.string().min(1, "Password is required."),
});

const registerSchema = z.object({
  full_name: z.string().trim().min(2, "Full name must be at least 2 characters."),
  email: z.string().email("Enter a valid email address."),
  password: z.string().min(8, "Password must be at least 8 characters."),
});

type LoginFormValues = z.infer<typeof loginSchema>;
type RegisterFormValues = z.infer<typeof registerSchema>;

export function AuthPanel() {
  const { signIn, register, startDemo } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [serverError, setServerError] = useState<string | null>(null);
  const [demoPending, setDemoPending] = useState(false);

  const loginForm = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  const registerForm = useForm<RegisterFormValues>({
    resolver: zodResolver(registerSchema),
    defaultValues: { full_name: "", email: "", password: "" },
  });

  const onLoginSubmit = loginForm.handleSubmit(async (values) => {
    setServerError(null);
    try {
      await signIn(values);
    } catch (error) {
      setServerError(formatPatientErrorMessage(error, "Sign-in failed."));
    }
  });

  const onRegisterSubmit = registerForm.handleSubmit(async (values) => {
    setServerError(null);
    const detectedTz =
      typeof Intl !== "undefined"
        ? Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"
        : "UTC";
    try {
      await register({ ...values, timezone: detectedTz });
    } catch (error) {
      setServerError(formatPatientErrorMessage(error, "Registration failed."));
    }
  });

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            {mode === "login" ? "Account Sign In" : "Patient Account Registration"}
          </h2>
          <p className="text-xs text-slate-500">
            Public registration creates patient accounts only. Clinician accounts are provisioned by
            an administrator.
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1">
          <button
            type="button"
            onClick={() => {
              setMode("login");
              setServerError(null);
            }}
            className={`rounded-md px-3 py-1 text-xs font-medium ${
              mode === "login" ? "bg-teal-700 text-white" : "text-slate-700 hover:bg-slate-200"
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("register");
              setServerError(null);
            }}
            className={`rounded-md px-3 py-1 text-xs font-medium ${
              mode === "register" ? "bg-teal-700 text-white" : "text-slate-700 hover:bg-slate-200"
            }`}
          >
            Register Patient
          </button>
        </div>
      </div>

      {serverError && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
        >
          {serverError}
        </div>
      )}

      {mode === "login" ? (
        <form onSubmit={onLoginSubmit} className="mt-4 grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="login-email" className="block text-sm font-medium text-slate-700">
              Email
            </label>
            <input
              id="login-email"
              type="email"
              autoComplete="email"
              {...loginForm.register("email")}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            {loginForm.formState.errors.email && (
              <p className="mt-1 text-xs text-rose-700">
                {loginForm.formState.errors.email.message}
              </p>
            )}
          </div>

          <div>
            <label htmlFor="login-password" className="block text-sm font-medium text-slate-700">
              Password
            </label>
            <input
              id="login-password"
              type="password"
              autoComplete="current-password"
              {...loginForm.register("password")}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            {loginForm.formState.errors.password && (
              <p className="mt-1 text-xs text-rose-700">
                {loginForm.formState.errors.password.message}
              </p>
            )}
          </div>

          <div className="sm:col-span-2">
            <button
              type="submit"
              disabled={loginForm.formState.isSubmitting}
              className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
            >
              {loginForm.formState.isSubmitting ? "Signing in..." : "Sign In"}
            </button>
          </div>
        </form>
      ) : (
        <form onSubmit={onRegisterSubmit} className="mt-4 grid gap-4 sm:grid-cols-3">
          <div>
            <label htmlFor="reg-name" className="block text-sm font-medium text-slate-700">
              Full Name
            </label>
            <input
              id="reg-name"
              type="text"
              autoComplete="name"
              {...registerForm.register("full_name")}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            {registerForm.formState.errors.full_name && (
              <p className="mt-1 text-xs text-rose-700">
                {registerForm.formState.errors.full_name.message}
              </p>
            )}
          </div>

          <div>
            <label htmlFor="reg-email" className="block text-sm font-medium text-slate-700">
              Email
            </label>
            <input
              id="reg-email"
              type="email"
              autoComplete="email"
              {...registerForm.register("email")}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            {registerForm.formState.errors.email && (
              <p className="mt-1 text-xs text-rose-700">
                {registerForm.formState.errors.email.message}
              </p>
            )}
          </div>

          <div>
            <label htmlFor="reg-password" className="block text-sm font-medium text-slate-700">
              Password (min 8 chars)
            </label>
            <input
              id="reg-password"
              type="password"
              autoComplete="new-password"
              {...registerForm.register("password")}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            {registerForm.formState.errors.password && (
              <p className="mt-1 text-xs text-rose-700">
                {registerForm.formState.errors.password.message}
              </p>
            )}
          </div>

          <div className="sm:col-span-3">
            <button
              type="submit"
              disabled={registerForm.formState.isSubmitting}
              className="rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
            >
              {registerForm.formState.isSubmitting
                ? "Creating account..."
                : "Create Patient Account"}
            </button>
          </div>
        </form>
      )}

      <div className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-700">
        <div>
          <p className="font-semibold text-slate-900">Non-Clinical Sample Prescription Demo</p>
          <p className="mt-0.5 text-slate-600">
            Creates a separate temporary demo workspace just for this browser session (kept isolated
            from other visitors and real patient cases; expires automatically). Do not upload
            personal medical documents in demo mode.
          </p>
        </div>
        <button
          type="button"
          disabled={demoPending}
          onClick={async () => {
            setServerError(null);
            setDemoPending(true);
            try {
              await startDemo();
            } catch (error) {
              setServerError(formatPatientErrorMessage(error, "Unable to launch demo workspace."));
            } finally {
              setDemoPending(false);
            }
          }}
          className="rounded-md border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-100 disabled:opacity-50"
        >
          {demoPending ? "Starting Demo..." : "Try Non-Clinical Sample Demo"}
        </button>
      </div>
    </section>
  );
}

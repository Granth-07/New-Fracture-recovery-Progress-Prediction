import { createContext, useContext, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  fetchCurrentUser,
  loginUser,
  logoutUser,
  registerPatient,
  type AuthSessionResponse,
  type LoginPayload,
  type RegisterPayload,
  type UserPublic,
} from "../../lib/api";

interface AuthContextValue {
  user: UserPublic | null;
  isLoading: boolean;
  error: Error | null;
  signIn: (payload: LoginPayload) => Promise<AuthSessionResponse>;
  register: (payload: RegisterPayload) => Promise<AuthSessionResponse>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();

  const sessionQuery = useQuery({
    queryKey: ["auth", "me"],
    queryFn: fetchCurrentUser,
    retry: false,
  });

  const loginMutation = useMutation({
    mutationFn: loginUser,
    onSuccess: (session) => {
      queryClient.clear();
      queryClient.setQueryData(["auth", "me"], session);
    },
  });

  const registerMutation = useMutation({
    mutationFn: registerPatient,
    onSuccess: (session) => {
      queryClient.clear();
      queryClient.setQueryData(["auth", "me"], session);
    },
  });

  const logoutMutation = useMutation({
    mutationFn: logoutUser,
    onSettled: () => {
      queryClient.clear();
      queryClient.setQueryData(["auth", "me"], null);
    },
  });

  return (
    <AuthContext.Provider
      value={{
        user: sessionQuery.data?.user ?? null,
        isLoading: sessionQuery.isLoading,
        error: sessionQuery.error,
        signIn: loginMutation.mutateAsync,
        register: registerMutation.mutateAsync,
        signOut: logoutMutation.mutateAsync,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}

"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import {
  getAuthSession,
  isAccessTokenFresh,
  tryRefreshSession,
  type ApiUserProfile,
} from "@/lib/api-client";

export type AuthGuardState = "checking" | "authenticated" | "unauthenticated";

export function useAuthGuard(): {
  authState: AuthGuardState;
  user: ApiUserProfile | null;
} {
  const pathname = usePathname();
  const router = useRouter();
  const [authState, setAuthState] = useState<AuthGuardState>("checking");
  const [user, setUser] = useState<ApiUserProfile | null>(null);

  useEffect(() => {
    let active = true;

    const redirectToLogin = () => {
      if (!active) return;
      setUser(null);
      setAuthState("unauthenticated");
      const search = typeof window !== "undefined" ? window.location.search : "";
      const fullPath = pathname && pathname !== "/login" ? `${pathname}${search}` : "/workspace";
      router.replace(`/login?next=${encodeURIComponent(fullPath)}`);
    };

    const verifySession = async () => {
      const existing = getAuthSession();
      if (existing?.accessToken && isAccessTokenFresh(existing.accessToken)) {
        if (!active) return;
        setUser(existing.user);
        setAuthState("authenticated");
        return;
      }
      const refreshed = await tryRefreshSession();
      if (!active) return;
      if (refreshed?.accessToken && isAccessTokenFresh(refreshed.accessToken)) {
        setUser(refreshed.user);
        setAuthState("authenticated");
      } else {
        redirectToLogin();
      }
    };

    void verifySession();

    const onAuthChanged = () => {
      const latest = getAuthSession();
      if (latest?.accessToken && isAccessTokenFresh(latest.accessToken)) {
        setUser(latest.user);
        setAuthState("authenticated");
      } else {
        redirectToLogin();
      }
    };
    window.addEventListener("cra-auth-changed", onAuthChanged);
    return () => {
      active = false;
      window.removeEventListener("cra-auth-changed", onAuthChanged);
    };
  }, [pathname, router]);

  return { authState, user };
}

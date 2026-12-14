import { Suspense } from "react";
import { AuthPage } from "@/components/auth-page";

export default function LoginPage() {
  return <Suspense fallback={<div className="grid min-h-screen place-items-center">Loading sign in…</div>}><AuthPage mode="login" /></Suspense>;
}

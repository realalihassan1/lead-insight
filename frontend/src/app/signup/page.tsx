import { Suspense } from "react";
import { AuthPage } from "@/components/auth-page";

export default function SignupPage() {
  return <Suspense fallback={<div className="grid min-h-screen place-items-center">Loading sign up…</div>}><AuthPage mode="signup" /></Suspense>;
}

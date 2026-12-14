import path from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = path.dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  outputFileTracingRoot: frontendRoot,
  // Legacy URLs from the old multi-page flow now point at the single
  // Find & Qualify Leads workspace.
  async redirects() {
    return [
      { source: "/qualified", destination: "/leads", permanent: false },
      { source: "/campaigns", destination: "/leads", permanent: false },
    ];
  },
};

export default nextConfig;

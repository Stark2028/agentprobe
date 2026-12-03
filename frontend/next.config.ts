import type { NextConfig } from "next";

const backend = process.env.AGENTPROBE_BACKEND_URL ?? "http://127.0.0.1:8010";
const config: NextConfig = {
  output: "standalone",
  agentRules: false,
  poweredByHeader: false,
  async rewrites() {
    return [{source: "/gateway/:path*", destination: backend + "/:path*"}];
  },
};
export default config;

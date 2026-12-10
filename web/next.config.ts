import type { NextConfig } from "next";
import { initOpenNextCloudflareForDev } from "@opennextjs/cloudflare";

// `next dev` gets the Worker bindings (the D1 database DB) from a local Wrangler environment.
initOpenNextCloudflareForDev();

const nextConfig: NextConfig = {
  async redirects() {
    return [
      {
        source: "/:path*",
        has: [{ type: "host", value: "www.theangryshopper.com" }],
        destination: "https://theangryshopper.com/:path*",
        permanent: true,
      },
    ];
  },
};

export default nextConfig;

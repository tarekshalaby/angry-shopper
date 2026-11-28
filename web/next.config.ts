import type { NextConfig } from "next";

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

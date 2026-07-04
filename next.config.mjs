/** @type {import('next').NextConfig} */
const nextConfig = {
  images: {
    remotePatterns: [
      // Cloudflare R2 公開網域（部署時改成實際網域）
      { protocol: "https", hostname: "**.r2.dev" },
      { protocol: "https", hostname: "**.r2.cloudflarestorage.com" },
    ],
  },
  // 自助開案精靈：同源代理到 FastAPI，讓統包手機瀏覽器免 CORS、不受 quick tunnel 換網址影響。
  // Next 伺服器端內部轉發，故用 localhost:8000（web 與 api 同主機）。
  async rewrites() {
    const apiBase = process.env.API_INTERNAL_URL ?? "http://localhost:8000";
    return [
      { source: "/api/setup/:path*", destination: `${apiBase}/setup/:path*` },
    ];
  },
};

export default nextConfig;

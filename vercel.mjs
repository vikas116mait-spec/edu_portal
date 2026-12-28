const rawApiOrigin = process.env.CS_PORTAL_API_ORIGIN?.trim();
const apiOrigin = rawApiOrigin?.replace(/\/+$/, "");

if (apiOrigin) {
  const parsedApiOrigin = new URL(apiOrigin);
  if (parsedApiOrigin.protocol !== "https:" || parsedApiOrigin.pathname !== "/") {
    throw new Error(
      "CS_PORTAL_API_ORIGIN must be an HTTPS origin without a path."
    );
  }
}

// Keep in step with CONTENT_SECURITY_POLICY in server.py, which covers
// local runs; on Vercel the pages are served from here instead.
const contentSecurityPolicy = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "font-src 'self'",
  "img-src 'self' data:",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

export const config = {
  framework: null,
  outputDirectory: "public",
  headers: [
    {
      source: "/((?!api/).*)",
      headers: [
        { key: "Content-Security-Policy", value: contentSecurityPolicy },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      ],
    },
  ],
  rewrites: apiOrigin
    ? [
        {
          source: "/api/:path*",
          destination: `${apiOrigin}/api/:path*`,
        },
      ]
    : [],
};

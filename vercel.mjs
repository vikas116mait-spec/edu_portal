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

export const config = {
  framework: null,
  outputDirectory: "public",
  headers: [
    {
      // Pages, scripts and styles. The bundled starter documents are left
      // out: a browser's PDF viewer must not inherit the page content
      // policy, the same as for uploaded documents in server.py.
      source: "/((?!api/|starter/).*)",
      headers: [
        {
          // Kept as one literal string: Vercel's hosted build reported this
          // value as missing when it was assembled in a variable.
          // Keep in step with CONTENT_SECURITY_POLICY in server.py.
          key: "Content-Security-Policy",
          value:
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
        },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      ],
    },
    {
      source: "/starter/(.*)",
      headers: [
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

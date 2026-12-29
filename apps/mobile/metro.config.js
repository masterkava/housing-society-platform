const http = require("node:http");
const path = require("node:path");
const { getDefaultConfig } = require("expo/metro-config");

const config = getDefaultConfig(__dirname);

// React Native needs exactly one React, and the version it was built with. The shared packages are
// developed with the one of the web apps.
const single = /^(react|react-dom|@tanstack\/react-query)(\/.*)?$/;
const here = path.join(__dirname, "package.json");
const resolve = config.resolver.resolveRequest;
config.resolver.resolveRequest = (context, name, platform) =>
  (resolve ?? context.resolveRequest)(
    single.test(name) ? { ...context, originModulePath: here } : context,
    name,
    platform,
  );

// For looking at the app in a browser: it and the API share one origin, as the web apps do.
const enhance = config.server.enhanceMiddleware;
config.server.enhanceMiddleware = (middleware, server) => {
  const next = enhance ? enhance(middleware, server) : middleware;
  return (request, response, done) => {
    if (!request.url.startsWith("/api/")) return next(request, response, done);
    const { host: _host, origin: _origin, ...headers } = request.headers;
    const call = http.request(
      { host: "127.0.0.1", port: 8000, path: request.url, method: request.method, headers },
      (answer) => {
        response.writeHead(answer.statusCode, answer.headers);
        answer.pipe(response);
      },
    );
    call.on("error", () => response.writeHead(502).end());
    request.pipe(call);
  };
};

module.exports = config;

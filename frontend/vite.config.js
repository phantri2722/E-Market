import { createLogger, defineConfig } from "vite";

const logger = createLogger();
const logError = logger.error;
logger.error = (message, options) => {
  logError(message.replace(/(\/api\/v\d+\/search(?:\/previews)?)\?[^\s\x1b]+/g, "$1"), options);
};

export default defineConfig({
  customLogger: logger,
  server: {
    host: "127.0.0.1",
    strictPort: true,
    proxy: {
      "/api": {
        target: process.env.EMARKET_API_PROXY_TARGET ?? "http://127.0.0.1:8000",
        configure(proxy) {
          proxy.on("proxyReq", (outgoing, incoming) => {
            outgoing.setHeader("X-Forwarded-For", incoming.socket.remoteAddress ?? "127.0.0.1");
            outgoing.setHeader("X-Forwarded-Proto", incoming.socket.encrypted ? "https" : "http");
          });
        },
      },
    },
  },
});

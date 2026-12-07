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
      "/api": process.env.EMARKET_API_PROXY_TARGET ?? "http://127.0.0.1:8000",
    },
  },
});

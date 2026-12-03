FROM node:24-bookworm-slim AS build
WORKDIR /workspace
COPY package*.json ./
RUN npm ci
COPY . .
ARG AGENTPROBE_BACKEND_URL=http://backend:8010
ENV AGENTPROBE_BACKEND_URL=$AGENTPROBE_BACKEND_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:24-bookworm-slim
WORKDIR /app
ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3010
COPY --from=build --chown=node:node /workspace/.next/standalone ./
COPY --from=build --chown=node:node /workspace/.next/static ./.next/static
COPY --from=build --chown=node:node /workspace/public ./public
USER node
EXPOSE 3010
CMD ["node", "server.js"]

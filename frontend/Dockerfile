# node 24 ships npm 11, which matches the npm that generated package-lock.json.
# npm 10 (node 22) rejects this lock with EUSAGE on optional native deps.
# Base images pinned by digest, with the tag kept next to each one for
# humans. This pins the base layers only; `npm ci` still resolves at build
# time (package-lock.json is what holds it steady). See "Pinned container
# base images" in CONTRIBUTING.md for how to bump a digest.
FROM node:24-alpine@sha256:c20202e30389495313c0525dea9595a486ff2b09dda6bdf40bf95706e2498a54 AS builder

WORKDIR /app

COPY package*.json ./
RUN npm ci

# Vite inlines VITE_* at build time, so the API URL must arrive as a build arg.
ARG VITE_API_BASE_URL=http://localhost:8000/api/v1
ARG VITE_WS_BASE_URL=ws://localhost:8000
ARG VITE_APP_NAME="Dictation Web"
# src/config/env.ts reads six VITE_ variables; all six are declared here so
# none of them is stuck on its in-code fallback.
# Keep mock + debug as safe demo defaults: the frontend does not call the
# upload API yet, and GET /lessons/{id}/media does not exist so playback falls
# back. Job submit, cancel, retry and SSE progress are wired to the real API.
# The Data Source switch can use available API endpoints without a rebuild.
ARG VITE_API_MODE=mock
ARG VITE_ENABLE_DEBUG=true
ARG VITE_APP_ENV=production
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL \
    VITE_WS_BASE_URL=$VITE_WS_BASE_URL \
    VITE_APP_NAME=$VITE_APP_NAME \
    VITE_API_MODE=$VITE_API_MODE \
    VITE_ENABLE_DEBUG=$VITE_ENABLE_DEBUG \
    VITE_APP_ENV=$VITE_APP_ENV

COPY . .
RUN npm run build

# nginx:alpine, pinned by digest. Bump as described in CONTRIBUTING.md.
FROM nginx:alpine@sha256:7fc0fb4af7bf006aeb31aea88069976060f8f0a0a86b667126742cc17f4e31ae

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]

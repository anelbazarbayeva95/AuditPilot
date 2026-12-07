# AuditPilot frontend: a static Vite build served by nginx.
#
# VITE_API_BASE_URL is inlined at build time (Vite replaces import.meta.env.*
# while bundling), so it is a build arg, not a runtime environment variable:
# changing it means rebuilding the image. The browser calls this URL directly,
# so it must be reachable from the user's machine, not from inside Docker.
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_API_BASE_URL=http://localhost:8000
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

FROM nginx:1.27-alpine
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80

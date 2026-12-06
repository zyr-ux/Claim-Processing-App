FROM node:24-bookworm-slim AS build
WORKDIR /app
RUN npm install --global pnpm@10.28.2
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
ARG VITE_API_BASE_URL
RUN pnpm build

FROM nginx:1.28-alpine
COPY --from=build /app/dist/ /usr/share/nginx/html/

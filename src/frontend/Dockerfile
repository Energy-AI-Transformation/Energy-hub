# 1) 정적 빌드
FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# 2) 리버스 프록시 nginx 가 정적 파일까지 서빙 (nginx.conf 는 compose 에서 마운트)
FROM nginx:1.25-alpine
COPY --from=build /app/dist /usr/share/nginx/html

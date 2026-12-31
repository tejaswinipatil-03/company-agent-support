# Stage 1: Build React app with Vite
FROM node:20-alpine AS build

WORKDIR /app

COPY package.json ./
RUN npm install

COPY index.html vite.config.js ./
COPY src ./src
RUN npm run build

# Stage 2: Serve static files with Nginx
FROM nginx:alpine

ENV MAX_UPLOAD_SIZE_MB=10 \
    TRUSTED_PROXY_CIDR=127.0.0.1

COPY nginx.conf.template /etc/nginx/conf.d/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

CMD ["/bin/sh", "-c", "envsubst '${MAX_UPLOAD_SIZE_MB} ${TRUSTED_PROXY_CIDR}' < /etc/nginx/conf.d/default.conf.template > /etc/nginx/conf.d/default.conf && exec nginx -g 'daemon off;'"]

FROM node:24-alpine@sha256:116b800c3754b440ee0aa3ed2f20f5bf3d99a554bfd9adeea09ea8017f6e85f5 AS builder
WORKDIR /app
ARG VITE_COMPALLETTE_BUILD_REVISION=development
ENV VITE_COMPALLETTE_BUILD_REVISION=${VITE_COMPALLETTE_BUILD_REVISION}
COPY package*.json ./
RUN npm ci
COPY . ./
RUN npm run build

FROM nginx:alpine@sha256:7fc0fb4af7bf006aeb31aea88069976060f8f0a0a86b667126742cc17f4e31ae
RUN rm /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/nginx.conf
USER nginx
EXPOSE 8080 8443
# Bypass image entrypoint scripts that try to edit a read-only /etc/nginx.
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]

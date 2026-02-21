# BananaFlow UI — static Vite build served by nginx
FROM node:20-alpine AS build

WORKDIR /app
COPY package.json ./
RUN npm install

COPY . .

# Build args for Gemini API key and backend URL
ARG GEMINI_API_KEY=""
ARG VITE_BANANAFLOW_API_URL="http://localhost:8081"
ENV GEMINI_API_KEY=$GEMINI_API_KEY
ENV VITE_BANANAFLOW_API_URL=$VITE_BANANAFLOW_API_URL

RUN npm run build

# Serve with nginx
FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html

# nginx config for SPA routing
RUN echo 'server { \
    listen 8080; \
    location / { \
        root /usr/share/nginx/html; \
        index index.html; \
        try_files $uri $uri/ /index.html; \
    } \
}' > /etc/nginx/conf.d/default.conf

EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]

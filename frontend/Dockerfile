FROM node:20-slim AS build
WORKDIR /app
ENV NODE_OPTIONS=--max-old-space-size=3072 CI=false
COPY package.json yarn.lock ./
RUN corepack enable && yarn install --frozen-lockfile --ignore-engines
COPY . .
ARG REACT_APP_BACKEND_URL
ENV REACT_APP_BACKEND_URL=$REACT_APP_BACKEND_URL
RUN yarn build

FROM nginx:alpine
COPY --from=build /app/build /usr/share/nginx/html
RUN mkdir -p /etc/nginx/templates && printf 'server {\n  listen ${PORT};\n  root /usr/share/nginx/html;\n  location / { try_files $uri /index.html; }\n}\n' > /etc/nginx/templates/default.conf.template

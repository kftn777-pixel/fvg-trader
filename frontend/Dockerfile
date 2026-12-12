FROM node:20-slim AS build
WORKDIR /app
ENV NODE_OPTIONS=--max-old-space-size=2048 CI=false GENERATE_SOURCEMAP=false
COPY package.json yarn.lock ./
RUN corepack enable && yarn install --frozen-lockfile --ignore-engines
COPY . .
ARG REACT_APP_BACKEND_URL
ENV REACT_APP_BACKEND_URL=$REACT_APP_BACKEND_URL
RUN yarn build

FROM nginx:alpine
COPY --from=build /app/build /usr/share/nginx/html
COPY nginx.conf.template /etc/nginx/templates/default.conf.template

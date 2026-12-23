FROM nginx:stable-alpine
# BACKEND_URL is read when the container starts, so one image works in any environment.
ENV BACKEND_URL=http://backend:5000 MAX_UPLOAD_MB=11 NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY public/ /usr/share/nginx/html/
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO /dev/null http://127.0.0.1/ || exit 1

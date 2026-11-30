"""One shared Jinja2Templates instance -- routes_guilds, routes_settings, and
server all render into the same template directory, and must share this
single instance rather than each creating their own (a per-module instance
would silently diverge if a filter or global were ever registered on it)."""

from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory="app/web/templates")

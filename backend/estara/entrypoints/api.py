from .. import modules
from ..platform.app import add_cors, make_app

app = make_app("ESTARA API")
for r in modules.ROUTERS:
    app.include_router(r)
add_cors(app)

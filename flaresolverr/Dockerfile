# FlareSolverr with a Mesa (Vulkan/llvmpipe) WebGL stack instead of the stock
# image's SwiftShader.
#
# Why: since 2026-12-13 Cloudflare bot-classifies SwiftShader WebGL, so the
# official ghcr.io/flaresolverr/flaresolverr image loops on "Just a moment..."
# challenges and times out on every BGG game page
# (https://github.com/FlareSolverr/FlareSolverr/issues/1835).  Confirmed here
# 2026-12-31: stock image fails on boardgamegeek.com/boardgame/* pages; this
# build solves them in ~15-17s.
#
# The fix is purely the renderer: Chromium launched with --use-gl=angle
# --use-angle=vulkan (via Debian's /etc/chromium.d mechanism, which the image's
# /usr/bin/chromium wrapper sources) reports a Mesa llvmpipe renderer that
# Cloudflare accepts.  Keep the base tag pinned to a release so the site does
# not silently change under us; bump deliberately.
FROM ghcr.io/flaresolverr/flaresolverr:v3.5.2
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      mesa-vulkan-drivers libvulkan1 libgl1 libegl1 libgles2 libxext6 libx11-xcb1 \
 && rm -rf /var/lib/apt/lists/*
RUN printf 'CHROMIUM_FLAGS="$CHROMIUM_FLAGS --use-gl=angle --use-angle=vulkan --enable-features=Vulkan --ignore-gpu-blocklist"\n' > /etc/chromium.d/mesa
USER flaresolverr

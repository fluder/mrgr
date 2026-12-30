(function() {
    var apiUrlMap = ${API_URL};
    var hostname = document.location.hostname;
    window.config = {
        api_url: apiUrlMap[hostname] || apiUrlMap['default'] || document.location.origin,
        show_fps: "${SHOW_FPS}" === "1",
        replay_enabled: "${REPLAY_ENABLED}" === "1",
        website_enabled: "${WEBSITE_ENABLED}" === "1",
        replay_url: "${REPLAY_URL}",
        replay_scroll_ms: Number("${REPLAY_SCROLL_MS}") || 100
    };
})();

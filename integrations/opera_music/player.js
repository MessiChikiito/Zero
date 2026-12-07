const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

function normalized(text) {
    return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase()
        .replace(/[^\p{Letter}\p{Number}]+/gu, " ").trim();
}

function trackName(text) {
    return normalized(text).replace(/\s+(?:feat|featuring|ft|con)\s+.*$/, "");
}

function findTrack(query) {
    const words = normalized(query).split(" ").filter(Boolean);
    const keywords = words.filter(word => !["de", "por", "by"].includes(word));
    const required = keywords.length ? keywords : words;
    let best;
    let score = 0;
    const cards = document.querySelectorAll("ytmusic-responsive-list-item-renderer, ytmusic-card-shelf-renderer");
    for (const card of cards) {
        const link = [...card.querySelectorAll("a[href*='watch?']")].find(anchor => anchor.textContent.trim());
        if (!link) continue;
        const address = new URL(link.href);
        const id = address.searchParams.get("v");
        if (address.origin !== location.origin || address.pathname !== "/watch"
                || !/^[\w-]{11}$/.test(id || "")) continue;
        const title = link.textContent.trim();
        const titleWords = new Set(normalized(title).split(" "));
        const cardWords = new Set(normalized(`${title} ${card.innerText}`).split(" "));
        const artists = [...card.querySelectorAll("a[href*='channel/']")].map(anchor => anchor.textContent).join(" ");
        const artistWords = new Set(normalized(artists).split(" "));
        const titleMatches = required.filter(word => titleWords.has(word)).length;
        const artistMatches = required.filter(word => artistWords.has(word)).length;
        const matches = required.filter(word => cardWords.has(word)).length;
        if (!titleMatches || matches < Math.ceil(required.length * 0.65)) continue;
        const rank = matches * 4 + artistMatches * 2 + titleMatches
            + (normalized(title) === normalized(query) ? 2 : 0);
        if (rank > score) {
            score = rank;
            best = {id, title};
        }
    }
    return best;
}

async function handle(request) {
    const deadline = Date.now() + (request.type === "search" ? 8500 : 45000);
    if (request.type === "search") {
        while (Date.now() < deadline) {
            const track = findTrack(request.query);
            if (track) return track;
            await delay(400);
        }
        return {error: `No encontré una canción que coincida con «${request.query}».`};
    }
    let blocked = false;
    let attempted = false;
    while (Date.now() < deadline) {
        const video = document.querySelector("video.html5-main-video, video");
        const playingTitle = document.querySelector("ytmusic-player-bar .title")?.textContent.trim();
        const ad = document.querySelector("#movie_player.ad-showing");
        if (video && !video.paused && !video.ended && video.currentTime > 0 && !ad
                && playingTitle && trackName(playingTitle) === trackName(request.title)) {
            return {playing: true, title: playingTitle};
        }
        if (video && !attempted) {
            attempted = true;
            video.play().catch(error => {
                blocked = error.name === "NotAllowedError";
            });
        }
        if (blocked) {
            return {error: "Opera bloqueó la reproducción automática. Pulsa Reproducir una vez en la pestaña de YouTube Music."};
        }
        await delay(300);
    }
    return {error: "YouTube Music abrió la canción, pero no confirmó que esté sonando."};
}

async function moveInQueue(direction) {
    const bar = document.querySelector("ytmusic-player-bar");
    const button = bar?.querySelector(direction === "next" ? ".next-button" : ".previous-button");
    if (!button || button.hasAttribute("disabled") || button.getAttribute("aria-disabled") === "true") {
        return {error: direction === "next" ? "No hay otra canción en la cola." : "No hay una canción anterior."};
    }
    if (document.querySelector("#movie_player.ad-showing")) {
        return {error: "YouTube Music está reproduciendo un anuncio. La cola estará disponible al terminar."};
    }
    const oldTitle = bar.querySelector(".title")?.textContent.trim();
    const video = document.querySelector("video.html5-main-video, video");
    if (direction === "previous" && video?.currentTime > 3) {
        // Pasados los primeros segundos, el botón anterior suele reiniciar la pista actual.
        video.currentTime = 0;
    }
    button.click();
    const deadline = Date.now() + 10000;
    while (Date.now() < deadline) {
        const title = document.querySelector("ytmusic-player-bar .title")?.textContent.trim();
        if (title && title !== oldTitle && !document.querySelector("#movie_player.ad-showing")) {
            return {changed: true, title};
        }
        await delay(250);
    }
    return {error: "YouTube Music no confirmó el cambio de canción."};
}

chrome.runtime.onMessage.addListener((request, sender, respond) => {
    if (sender.id !== chrome.runtime.id) return;
    const url = new URL(location.href);
    if (request.type === "status") {
        const video = document.querySelector("video.html5-main-video, video");
        const active = video && !video.ended && Boolean(document.querySelector("ytmusic-player-bar .title")?.textContent.trim());
        respond({playing: Boolean(active && !video.paused), paused: Boolean(active && video.paused)});
        return;
    }
    if (["pause", "resume"].includes(request.type)) {
        const video = document.querySelector("video.html5-main-video, video");
        if (!video) return;
        if (request.type === "pause") {
            video.pause();
            respond({paused: video.paused});
            return;
        }
        video.play().then(() => respond({playing: !video.paused}), () => {
            respond({error: "YouTube Music no pudo reanudar la canción."});
        });
        return true;
    }
    if (request.type === "next" || request.type === "previous") {
        moveInQueue(request.type).then(respond, () => respond({error: "No pude cambiar la canción."}));
        return true;
    }
    if (!(request.type === "search" && url.pathname === "/search" && url.searchParams.get("q") === request.query)
            && !(request.type === "play" && url.pathname === "/watch" && url.searchParams.get("v") === request.id)) {
        return;
    }
    handle(request).then(respond, () => respond({error: "No pude leer el reproductor de YouTube Music."}));
    return true;
});

importScripts("connection.js");

const music = "https://music.youtube.com";
let socket;

function connect() {
    if (socket && socket.readyState <= WebSocket.OPEN) return;
    const link = new WebSocket(`ws://127.0.0.1:${zeroConnection.port}/`);
    socket = link;
    link.onopen = () => link.send(JSON.stringify({token: zeroConnection.token}));
    link.onclose = () => setTimeout(connect, 2000);
    link.onmessage = async ({data}) => {
        const request = JSON.parse(data);
        if (!["play", "pause", "resume", "next", "previous", "show"].includes(request.type)) return;
        let result;
        try {
            if (request.type === "show") result = await showMusic();
            else if (request.type === "play") result = await play(request);
            else result = await control(request.type, request.preferActiveSession);
        } catch (error) {
            result = {error: error.message || "YouTube Music no respondió."};
        }
        if (link.readyState === WebSocket.OPEN) link.send(JSON.stringify(result));
    };
}

async function askPage(tab, request, timeout) {
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) {
        let reply;
        try {
            reply = await chrome.tabs.sendMessage(tab, request);
        } catch {
            // Todavía no se ha cargado el script de la página nueva.
        }
        if (reply) return reply;
        await new Promise(resolve => setTimeout(resolve, 300));
    }
    throw new Error("YouTube Music tardó demasiado en cargar la canción.");
}

async function musicTab() {
    const stored = (await chrome.storage.session.get("musicTab")).musicTab;
    if (Number.isInteger(stored)) {
        const tab = await chrome.tabs.get(stored).catch(() => null);
        if (tab && new URL(tab.pendingUrl || tab.url || "about:blank").origin === music) return tab;
    }
    // Reutiliza la pestaña de YouTube Music que el usuario ya tenga abierta.
    const [open] = await chrome.tabs.query({url: "https://music.youtube.com/*"});
    if (open) await chrome.storage.session.set({musicTab: open.id});
    return open || null;
}

async function control(type, preferActiveSession) {
    let tab = await musicTab();
    if (!tab) return {systemFallback: true, error: "Zero no tiene una canción activa en YouTube Music."};
    if (preferActiveSession) {
        const status = await askPage(tab.id, {type: "status"}, 1500).catch(() => null);
        if (!status?.playing) {
            const candidates = await chrome.tabs.query({url: "https://music.youtube.com/*"});
            const sessions = await Promise.all(candidates.map(async candidate => ({
                tab: candidate,
                status: candidate.id === tab.id ? status
                    : await askPage(candidate.id, {type: "status"}, 1500).catch(() => null)
            })));
            const {pausedMusicTab} = await chrome.storage.session.get("pausedMusicTab");
            const target = sessions.find(session => session.status?.playing)
                || (type === "resume" && sessions.find(session => session.tab.id === pausedMusicTab
                                                       && session.status?.paused));
            if (!target) return {systemFallback: true};
            tab = target.tab;
            await chrome.storage.session.set({musicTab: tab.id});
        }
    }
    if (type === "pause" || type === "resume") {
        const result = await askPage(tab.id, {type}, 3000);
        if (type === "pause" && result.paused) {
            await chrome.storage.session.set({pausedMusicTab: tab.id});
        } else if (type === "resume" && result.playing) {
            await chrome.storage.session.remove("pausedMusicTab");
        }
        return result;
    }
    try {
        // Un salto solo se envía una vez, aunque la página navegue antes de contestar.
        return await chrome.tabs.sendMessage(tab.id, {type})
            || {error: "YouTube Music no tiene abierta una cola de reproducción."};
    } catch {
        return {error: "YouTube Music no tiene abierta una cola de reproducción."};
    }
}

async function showMusic() {
    let tab = await musicTab();
    if (tab) {
        await chrome.tabs.update(tab.id, {active: true});
    } else {
        tab = await chrome.tabs.create({url: music, active: true});
        await chrome.storage.session.set({musicTab: tab.id});
    }
    const window = await chrome.windows.get(tab.windowId);
    const focus = {focused: true};
    if (window.state === "minimized") focus.state = "normal";
    await chrome.windows.update(tab.windowId, focus);
    return {shown: true};
}

async function play(request) {
    const queries = Array.isArray(request.queries) && request.queries.length
        ? request.queries : [request.query];
    let tab = await musicTab();
    const missed = [];
    let lastError = "";
    for (const query of queries) {
        const search = new URL("/search", music);
        search.searchParams.set("q", query);
        if (tab) {
            await chrome.tabs.update(tab.id, {url: search.href});
        } else {
            tab = await chrome.tabs.create({url: search.href, active: false});
            await chrome.storage.session.set({musicTab: tab.id});
        }
        const track = await askPage(tab.id, {type: "search", query}, 11000);
        if (!track.id) {
            missed.push(`«${query}»`);
            lastError = track.error || lastError;
            continue;
        }
        const watch = new URL("/watch", music);
        watch.searchParams.set("v", track.id);
        await chrome.tabs.update(tab.id, {url: watch.href});
        const state = await askPage(tab.id, {type: "play", id: track.id, title: track.title}, 30000);
        if (state.playing) return {playing: true, title: state.title || track.title};
        lastError = state.error || lastError;
    }
    if (missed.length) return {error: `No encontré una canción que coincida con ${missed.join(" ni ")}.`};
    return {error: lastError || "YouTube Music no confirmó la reproducción."};
}

chrome.alarms.onAlarm.addListener(alarm => {
    if (alarm.name === "zero") connect();
});
chrome.alarms.create("zero", {periodInMinutes: 0.5});
connect();

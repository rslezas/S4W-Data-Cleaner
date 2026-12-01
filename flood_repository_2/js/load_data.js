function loadJSON(path) {
    return new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open("GET", path);
        request.timeout = 30000;
        request.onload = () => {
            if (request.status < 200 || request.status >= 300) {
                reject(new Error(`${path}: HTTP ${request.status}`));
                return;
            }
            try {
                resolve(JSON.parse(request.responseText.replace(/^\uFEFF/, "")));
            } catch (error) {
                reject(new Error(`${path}: invalid JSON (${error.message})`));
            }
        };
        request.onerror = () => reject(new Error(`${path}: network error`));
        request.ontimeout = () => reject(new Error(`${path}: request timed out`));
        request.send();
    });
}

// Observation media: the "media" column holds "|"-separated paths under media/ (or online URLs).
function getMediaPaths(row) {
    return String(row?.media || "")
        .split("|")
        .map(path => path.trim().replace(/\\/g, "/"))
        .filter(path =>
            /^https?:\/\//i.test(path) ||
            (/^media\//.test(path) && !path.includes(".."))
        );
}

// Map each observation_id to its media paths.
function buildMediaMap(rows) {
    const mediaMap = {};

    rows.forEach(row => {
        const id = String(row.observation_id || "").trim();
        const paths = getMediaPaths(row);

        if (id && paths.length) mediaMap[id] = paths;
    });

    return mediaMap;
}

// Turn a media path into a loadable URL, encoding each folder and file name.
function mediaPathToURL(path) {
    if (/^https?:\/\//i.test(path)) return path;
    return path.split("/").map(encodeURIComponent).join("/");
}

function isVideoPath(path) {
    return /\.(mp4|mov|m4v|webm)(\?.*)?$/i.test(path);
}

// Photo/video viewer with Previous and Next buttons for one or more media paths.
// height "100%" fills the parent frame; fit is the CSS object-fit for photos.
function createMediaCarousel(paths, altText, height = "240px", fit = "contain") {
    const fill = height === "100%";
    const wrapper = document.createElement("div");
    const mediaContainer = document.createElement("div");

    if (fill) {
        wrapper.style.cssText = "display:flex;flex-direction:column;width:100%;height:100%;";
        mediaContainer.style.cssText = "flex:1;min-height:0;";
    }
    let current = 0;

    function show() {
        const path = paths[current];
        const isVideo = isVideoPath(path);
        const element = document.createElement(isVideo ? "video" : "img");

        element.src = mediaPathToURL(path);
        element.style.cssText =
            `display:block;width:100%;height:${height};` +
            `object-fit:${isVideo ? "contain" : fit};` +
            (isVideo ? "background:#000;" : "");

        if (isVideo) {
            element.controls = true;
            element.preload = "metadata";
        } else {
            element.alt = altText;
            element.loading = "lazy";
        }

        mediaContainer.replaceChildren(element);

        if (counter) {
            counter.textContent =
                `${isVideo ? "Video" : "Photo"} ${current + 1} of ${paths.length}`;
        }
    }

    wrapper.appendChild(mediaContainer);

    let counter = null;

    if (paths.length > 1) {
        const controls = document.createElement("div");
        controls.style.cssText = fill
            ? "display:flex;justify-content:space-between;align-items:center;gap:8px;padding:4px 6px;font-size:12px;"
            : "display:flex;justify-content:space-between;align-items:center;gap:8px;margin:8px 0;";

        const previous = document.createElement("button");
        previous.textContent = "Previous";
        previous.onclick = () => {
            current = (current - 1 + paths.length) % paths.length;
            show();
        };

        counter = document.createElement("span");

        const next = document.createElement("button");
        next.textContent = "Next";
        next.onclick = () => {
            current = (current + 1) % paths.length;
            show();
        };

        controls.append(previous, counter, next);
        wrapper.appendChild(controls);
    }

    show();
    return wrapper;
}

function loadCSV(path) {
    return new Promise((resolve, reject) => {
        Papa.parse(path, {
            download: true,
            header: true,
            skipEmptyLines: "greedy",

            // Remove surrounding spaces and any leading BOM.
            transformHeader: header =>
                header.replace(/^\uFEFF/, "").trim(),

            complete: results => {
                if (results.errors.length > 0) {
                    reject(new Error(
                        `${path}: ${results.errors[0].message}`
                    ));
                    return;
                }

                resolve(results.data);
            },

            error: error => {
                reject(new Error(`${path}: ${error.message}`));
            }
        });
    });
}
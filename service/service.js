const dial = require("@patrickkfkan/peer-dial");
const express = require('express');
const cors = require('cors');
const uuid = require('uuid');
const app = express();

const corsOptions = {
    origin: '*',
    methods: 'GET,HEAD,PUT,PATCH,POST,DELETE',
    credentials: true,
    optionsSuccessStatus: 204
};

app.use(cors(corsOptions));

// --- KidsTubeFilter: ponte para o servidor de regras na rede local --------------------
// A página do YouTube é https e não pode chamar http da LAN; o serviço (na TV) pode.
const KIDS_SERVER = 'http://192.168.0.61:8080';
const http = require('http');

function kidsProxy(method, path, body, res) {
    const url = new URL(KIDS_SERVER + path);
    const req = http.request({
        hostname: url.hostname, port: url.port || 80, path: url.pathname, method,
        headers: body ? { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) } : {},
        timeout: 8000,
    }, (up) => {
        let data = '';
        up.on('data', (chunk) => { data += chunk; });
        up.on('end', () => { res.status(up.statusCode || 502).type('application/json').send(data); });
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', (e) => { if (!res.headersSent) res.status(502).json({ ok: false, error: String(e.message || e) }); });
    if (body) req.write(body);
    req.end();
}

app.get('/kids/config', (req, res) => kidsProxy('GET', '/api/config', null, res));
app.post('/kids/event', express.text({ type: '*/*', limit: '64kb' }), (req, res) => kidsProxy('POST', '/api/events', typeof req.body === 'string' ? req.body : JSON.stringify(req.body || {}), res));
app.post('/kids/usage', express.text({ type: '*/*', limit: '64kb' }), (req, res) => kidsProxy('POST', '/api/usage', typeof req.body === 'string' ? req.body : JSON.stringify(req.body || {}), res));
app.post('/kids/watch', express.text({ type: '*/*', limit: '64kb' }), (req, res) => kidsProxy('POST', '/api/watch', typeof req.body === 'string' ? req.body : JSON.stringify(req.body || {}), res));
// -------------------------------------------------------------------------------------

const PORT = global.isTizenTube ? 8095 : 8085;
const apps = {
    "YouTube": {
        name: "YouTube",
        state: "stopped",
        allowStop: true,
        pid: null,
        additionalData: {},
        launch(launchData) {
            const tbPackageId = tizen.application.getAppInfo().packageId;
            tizen.application.launchAppControl(
                new tizen.ApplicationControl(
                    "http://tizen.org/appcontrol/operation/view",
                    null,
                    null,
                    null,
                    [
                        new tizen.ApplicationControlData("module", [JSON.stringify(
                            {
                                // KidsTubeFilter: o cast abre o KidsTube (com filtro), não o TizenTube original
                                moduleName: 'ricardofelix1984/tizenkidstubefilter',
                                moduleType: 'gh',
                                args: launchData
                            }
                        )])
                    ]
                ), `${tbPackageId}.${global.isTizenTube ? 'TizenTubeStandalone' : 'TizenBrewStandalone'}`);
        }
    }
};

const dialServer = new dial.Server({
    expressApp: app,
    port: PORT,
    prefix: "/dial",
    manufacturer: 'Reis Can',
    modelName: 'TizenBrew',
    friendlyName: `TizenTube (${tizen.systeminfo.getCapability('http://tizen.org/system/model_name')})`,
    uuid: uuid.v5(tizen.systeminfo.getCapability('http://tizen.org/system/tizenid'), '4bcbc514-bdd6-4163-8215-316526fd1d9b'),
    delegate: {
        getApp(appName) {
            return apps[appName];
        },
        launchApp(appName, launchData, callback) {
            console.log(`Got request to launch ${appName} with launch data: ${launchData}`);
            const app = apps[appName];
            if (app) {
                const parsedData = launchData.split('&').reduce((acc, cur) => {
                    const parts = cur.split('=');
                    const key = parts[0];
                    const value = parts[1];
                
                    if (typeof value !== 'undefined') {
                        acc[key] = value;
                    } else {
                        acc[key] = '';
                    }
                
                    return acc;
                }, {});
                
                if (parsedData.yumi) {
                    app.additionalData = parsedData;
                    app.state = "running"
                    callback("");
                    return;
                }
                app.pid = "run";
                app.state = "starting";
                app.launch(launchData);
                app.state = "running";
            }
            callback(app.pid);
        },
        stopApp(appName, pid, callback) {
            console.log(`Got request to stop ${appName} with pid: ${pid}`);
            const app = apps[appName];
            if (app && app.pid === pid) {
                app.pid = null;
                app.state = "stopped";
                callback(true);
            } else {
                callback(false);
            }
        }
    }
});


setInterval(() => {
    tizen.application.getAppsContext((appsContext) => {
        const tbPackageId = tizen.application.getAppInfo().packageId;
        const app = appsContext.find(app => app.appId === `${tbPackageId}.${global.isTizenTube ? 'TizenTubeStandalone' : 'TizenBrewStandalone'}`);
        if (!app) {
            apps["YouTube"].state = "stopped";
            apps["YouTube"].pid = null;
            apps["YouTube"].additionalData = {};
        }
    });
}, 5000);

app.listen(PORT, () => {
    dialServer.start();
});
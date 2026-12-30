// 本專案的 Node-RED 設定。
// 編輯器與 Admin API 需要登入：帳號 admin，密碼 = 控制 Token (由 scripts/start_nodered.sh 放進環境變數)。
// 原因：手機要能連到 1880，同一個區網的人也看得到編輯器，不上鎖的話任何人都能改 flow。
// 儀表板 /dashboard 與 /api/* 不受影響 (控制指令另外用 X-API-Key 驗證)。
const token = process.env.APP_TOKEN || "";
const admin = { username: "admin", permissions: "*" };

module.exports = {
    adminAuth: {
        type: "credentials",
        users: function (username) {
            return Promise.resolve(username === "admin" ? admin : null);
        },
        authenticate: function (username, password) {
            const ok = username === "admin" && token !== "" && password === token;
            return Promise.resolve(ok ? admin : null);
        }
    }
};

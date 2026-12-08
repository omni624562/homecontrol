// 安全頁：User-Agent 縮短成看得懂的工具名稱

/** User-Agent 太長：只留看得懂的部分（例如 Windows Chrome 120、curl 7）。 */
export function toolName(ua: string): string {
  if (!ua || ua.startsWith("（")) return ua || "（沒有說自己是誰）";
  const os = /Macintosh|Mac OS X/.test(ua) ? "Mac" : /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iPhone" : /Linux|X11/.test(ua) ? "Linux" : "";
  const bot = ua.match(/(?:compatible;\s*)?([A-Za-z][\w.-]*(?:bot|scan|crawler|spider|watch|Expanse)[\w.-]*)/i);
  if (bot && !/Chrome|Firefox|Safari/.test(bot[1])) return bot[1];
  const br = ua.match(/(Edg|Firefox|Chrome|Version\/[\d.]+ Safari|curl|Wget|python-requests|python-httpx|Go-http-client|zgrab|okhttp|libwww-perl|Nuclei|masscan)\/?(\d+)?/i);
  if (!br) return ua.length > 32 ? `${ua.slice(0, 30)}…` : ua;
  const name = br[1] === "Edg" ? "Edge" : br[1].startsWith("Version") ? "Safari" : br[1];
  return `${os} ${name}${br[2] ? ` ${br[2]}` : ""}`.trim();
}

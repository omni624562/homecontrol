// 紀錄裡的錄影連結是家庭中控的網址。在家庭中控裡用相對路徑；資安中心開頁時設成家庭中控的位址
let base = "";
export const setHub = (url: string) => { base = url; };
export const hubLink = (link: string) => base + link.replace(/^\//, "");

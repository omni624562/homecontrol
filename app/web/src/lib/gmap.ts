// 在 Google 地圖打開某個經緯度（家人點了才開，只帶那個城市的位置）
export const gmap = (p: { lat: number; lon: number }) => `https://www.google.com/maps/search/?api=1&query=${p.lat},${p.lon}`;

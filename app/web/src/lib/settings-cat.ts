import { createContext } from "react";

// 設定頁目前的分類名稱：卡片標題跟分類一樣時（例如「畫面」頁裡的「畫面」卡），不再重複一條標題列
export const CatTitle = createContext<string | undefined>(undefined);

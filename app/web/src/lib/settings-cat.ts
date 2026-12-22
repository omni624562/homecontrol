import { createContext } from "react";

// 設定頁目前的分類名稱：卡片標題跟分類一樣時（例如「畫面」頁裡的「畫面」卡），不再重複一條標題列
export const CatTitle = createContext<string | undefined>(undefined);

// 已經在一個大框裡（安全頁收起來的那幾段）：SCard 不要再畫自己的框，變成大框裡的一段，標題放在裡面
export const FlatCards = createContext(false);

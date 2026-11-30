import { Route, Routes } from "react-router-dom";
import NotFoundPage from "./pages/NotFoundPage";

// 分享页面在这里注册；不使用需要登录的页面布局。访问控制由分享 API 自行实现。
export default function ShareRoutes() {
  return (
    <Routes>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}

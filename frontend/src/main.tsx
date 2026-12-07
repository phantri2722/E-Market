import { createRoot } from "react-dom/client";
import { Storefront } from "./buyer/Storefront";

const root = document.getElementById("root");

if (!root) {
  throw new Error("The application root is missing.");
}

createRoot(root).render(<Storefront />);

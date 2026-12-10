import ReactDOM from "react-dom/client";
import { BrowserRouter as Router, Routes, Route } from "react-router-dom";
import { AlertBannerComponent } from "./components/bcgov-components";
import LandingPage from "./pages/LandingPage";
import "./index.scss";
import { AuthProvider } from "./auth/AuthContext";
import Callback from './pages/Callback'; // Your OIDC callback page
import { ChristmasModeProvider } from "./app/ChristmasModeContext";


// createrRoot takes an HTML element
// render method defines what to render in HTML container
// result displays <div id="root"> element
// root is like a container for content, managed by React. can be any word

const appElement = document.getElementById("app"); 

if (appElement) {
  ReactDOM.createRoot(appElement).render(
    <Router>
      <AuthProvider>
        <ChristmasModeProvider>
          <AlertBannerComponent />
          <Routes>
            <Route path="/" element={<LandingPage />} />
            <Route path="/callback" element={<Callback />} />
          </Routes>
        </ChristmasModeProvider>
      </AuthProvider>
    </Router>
  );
}

import type { Metadata } from "next";
import { Gantari, Playfair_Display } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";

const gantari = Gantari({ variable: "--font-gantari", subsets: ["latin"], weight: ["400", "500", "600"] });
const playfair = Playfair_Display({ variable: "--font-playfair", subsets: ["latin"], weight: "600" });

export const metadata: Metadata = {
  title: "Lenskart Assistant",
  description: "Tell us what you want. Get a verified pair of glasses.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${gantari.variable} ${playfair.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}

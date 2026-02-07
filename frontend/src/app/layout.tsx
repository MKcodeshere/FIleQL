import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "FileQL - Ask your database anything",
  description: "File-based Text-to-SQL engine. Bring your metadata, get answers.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-background text-text-primary antialiased">
        {children}
      </body>
    </html>
  );
}

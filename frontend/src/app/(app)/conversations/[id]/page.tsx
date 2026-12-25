"use client";
import { use } from "react";
import { ConversationView } from "@/components/conversation";
export default function P({ params }: { params: Promise<{ id: string }> }) { return <ConversationView id={use(params).id} />; }

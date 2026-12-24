import {joinSession} from "@microsoft/copilot-sdk/extension";
import {start} from "./bridge.mjs";

await start(joinSession);

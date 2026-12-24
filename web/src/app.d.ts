declare global {
    namespace App {
        interface Error {
            requestId?: string;
        }
        interface Locals {
            requestId: string;
        }
        interface PageState {
            /** Open picture or video: attachment id. */
            view?: number;
        }
    }
}

export {};

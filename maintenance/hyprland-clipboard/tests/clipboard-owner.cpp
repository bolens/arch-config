#include <xcb/xcb.h>
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <map>
#include <poll.h>
#include <string>
#include <vector>

// A real X11 INCR source. Each next chunk waits for the receiver's PropertyDelete.
// Only synthetic data is used; this client never reads the user's clipboard.
int main(int argc, char** argv) {
    const size_t chunkSize = argc > 2 ? std::stoul(argv[2]) : 1024 * 1024;
    const size_t chunks = argc > 1 ? std::stoul(argv[1]) : 32;
    xcb_connection_t* c = xcb_connect(nullptr, nullptr);
    if (xcb_connection_has_error(c)) return 2;
    auto atom = [&](const char* name) {
        auto* reply = xcb_intern_atom_reply(c, xcb_intern_atom(c, false, std::strlen(name), name), nullptr);
        if (!reply) std::exit(3);
        const auto a = reply->atom;
        std::free(reply);
        return a;
    };
    const auto clipboard = atom(argc > 3 && std::string(argv[3]) == "primary" ? "PRIMARY" : "CLIPBOARD");
    const auto targets = atom("TARGETS"), html = atom("text/html"), incr = atom("INCR");
    const auto utf8 = atom("UTF8_STRING"), plain = atom("text/plain");
    const auto screen = xcb_setup_roots_iterator(xcb_get_setup(c)).data;
    const auto window = xcb_generate_id(c);
    const uint32_t values[] = {screen->black_pixel, XCB_EVENT_MASK_STRUCTURE_NOTIFY | XCB_EVENT_MASK_EXPOSURE};
    xcb_create_window(c, XCB_COPY_FROM_PARENT, window, screen->root, 0, 0, 320, 200, 0,
                      XCB_WINDOW_CLASS_INPUT_OUTPUT, screen->root_visual, XCB_CW_BACK_PIXEL | XCB_CW_EVENT_MASK, values);
    const char wmClass[] = "clipboard-regression\0ClipboardRegression";
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, window, XCB_ATOM_WM_CLASS, XCB_ATOM_STRING, 8, sizeof(wmClass), wmClass);
    const char title[] = "Synthetic clipboard regression test";
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, window, XCB_ATOM_WM_NAME, XCB_ATOM_STRING, 8, sizeof(title) - 1, title);
    xcb_map_window(c, window);
    xcb_flush(c);
    std::cout << "WINDOW " << window << std::endl;

    std::vector<char> payload(chunkSize * chunks);
    for (size_t i = 0; i < payload.size(); ++i) payload[i] = 'a' + (i / 4096 + i % 4096) % 26;
    struct Transfer { xcb_atom_t property; size_t offset; };
    std::map<xcb_window_t, Transfer> transfers;
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(90);
    while (std::chrono::steady_clock::now() < deadline && !xcb_connection_has_error(c)) {
        pollfd fds[] = {{xcb_get_file_descriptor(c), POLLIN, 0}, {0, POLLIN, 0}};
        poll(fds, 2, 20);
        if (fds[1].revents & POLLIN) {
            std::string line;
            if (!std::getline(std::cin, line) || line == "quit") break;
            if (line == "own") {
                xcb_set_selection_owner(c, window, clipboard, XCB_CURRENT_TIME);
                xcb_flush(c);
                std::cout << "OWNER" << std::endl;
            }
        }
        while (auto* event = xcb_poll_for_event(c)) {
            const auto type = event->response_type & 0x7f;
            if (type == XCB_SELECTION_REQUEST) {
                const auto& e = *reinterpret_cast<xcb_selection_request_event_t*>(event);
                const auto property = e.property == XCB_ATOM_NONE ? e.target : e.property;
                xcb_selection_notify_event_t notify{};
                notify.response_type = XCB_SELECTION_NOTIFY;
                notify.time = e.time;
                notify.requestor = e.requestor;
                notify.selection = e.selection;
                notify.target = e.target;
                notify.property = property;
                if (e.target == targets) {
                    const xcb_atom_t offered[] = {targets, html, utf8, plain};
                    xcb_change_property(c, XCB_PROP_MODE_REPLACE, e.requestor, property, XCB_ATOM_ATOM, 32, 4, offered);
                } else if (e.target == html || e.target == utf8 || e.target == plain) {
                    const uint32_t events = XCB_EVENT_MASK_PROPERTY_CHANGE;
                    xcb_change_window_attributes(c, e.requestor, XCB_CW_EVENT_MASK, &events);
                    if (payload.size() <= 4096) {
                        xcb_change_property(c, XCB_PROP_MODE_REPLACE, e.requestor, property, html, 8, payload.size(), payload.data());
                    } else {
                        const uint32_t size = payload.size();
                        transfers[e.requestor] = {property, 0};
                        xcb_change_property(c, XCB_PROP_MODE_REPLACE, e.requestor, property, incr, 32, 1, &size);
                    }
                } else notify.property = XCB_ATOM_NONE;
                xcb_send_event(c, false, e.requestor, XCB_EVENT_MASK_NO_EVENT, reinterpret_cast<const char*>(&notify));
                xcb_flush(c);
            } else if (type == XCB_PROPERTY_NOTIFY) {
                const auto& e = *reinterpret_cast<xcb_property_notify_event_t*>(event);
                auto it = transfers.find(e.window);
                if (it != transfers.end() && e.atom == it->second.property && e.state == XCB_PROPERTY_DELETE) {
                    auto& t = it->second;
                    const size_t count = std::min(chunkSize, payload.size() - t.offset);
                    xcb_change_property(c, XCB_PROP_MODE_REPLACE, e.window, t.property, html, 8, count, payload.data() + t.offset);
                    t.offset += count;
                    xcb_flush(c);
                    if (!count) {
                        std::cout << "SENT " << e.window << " " << t.offset << std::endl;
                        transfers.erase(it);
                    }
                }
            } else if (type == XCB_DESTROY_NOTIFY) {
                transfers.erase(reinterpret_cast<xcb_destroy_notify_event_t*>(event)->window);
            }
            std::free(event);
        }
    }
    xcb_disconnect(c);
}

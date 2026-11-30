// Hardware-free qualification against the pinned producer's own signing helper
// and receipt store. Link the same sources as its history_udp_test target.
#define main upstream_receipt_regressions
#include "tests/history_udp_test.cpp"
#undef main

int main(int argc, char** argv) {
    assert(argc == 3);
    std::ifstream file(argv[1]);
    const auto fixture = Json::parse(file);
    auto packet = Json::parse(fixture.at("cases")[0].at("datagram").get<std::string>());
    const auto key_hex = fixture.at("test_key_hex").get<std::string>();
    Key key{};
    for (size_t i = 0; i < key.size(); ++i) {
        unsigned byte{};
        auto begin = key_hex.data() + i * 2;
        assert(std::from_chars(begin, begin + 2, byte, 16).ec == std::errc{});
        key[i] = static_cast<unsigned char>(byte);
    }
    const auto decoded = decode(packet.dump());
    assert(decoded);
    const Route route{1,{192,0,2,1},{192,0,2,2},514};
    const Candidate grant{decoded->pico,decoded->pi,decoded->assignment,std::string(32,'e'),decoded->epoch,key,route,"fixture","Fixture"};
    Receipts store(argv[2],grant.pi,std::string(32,'f'),Receipts::Open::Initialize);
    assert(store.prepare(grant) && store.activate(grant,decoded->boot,decoded->generation));
    auto checkpoint = Json::parse(store.observation(std::nullopt)).at("origin").get<std::string>();
    unsigned published = 0;
    for (unsigned i = 1; i <= 2049; ++i) {
        char occurrence[17];
        std::snprintf(occurrence,sizeof(occurrence),"%016x",i);
        packet[8] = std::to_string(i);
        packet[9][1] = occurrence;
        assert(bool(store.receive(signed_data(packet,key),route)) == (i <= 2048));
        auto page = Json::parse(store.observation(checkpoint));
        assert(page.at("state") == "ready");
        published += page.at("records").size();
        checkpoint = page.at("next");
    }
    assert(published == 2049); // one boot and 2,048 accepted completions
    std::cout << "2,048 receipts retained from empty; receipt 2,049 refused despite continuous reads\n";
}

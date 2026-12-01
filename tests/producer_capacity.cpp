// Hardware-free qualification against the pinned producer's own signing helper
// and receipt store. Link the same sources as its history_udp_test target.
#include "history_observation_transport.hpp"
#include <atomic>
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wreturn-type"
#define main upstream_receipt_regressions
#include "tests/history_udp_test.cpp"
#undef main
#pragma GCC diagnostic pop

int main(int argc, char** argv) {
    assert(argc == 3 || (argc == 4 && std::string_view(argv[3]) == "--serve"));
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
    std::atomic<std::int64_t> elapsed{0};
    const auto clock = [&] { const auto n=elapsed.load(); return Receipts::ClockSample{"service-fixture",1700000000+n,n,true}; };
    auto journal = std::make_shared<Receipts>(argv[2],grant.pi,std::string(32,'f'),Receipts::Open::Initialize,
                                              Receipts::Retention{clock,30720});
    auto& store = *journal;
    assert(store.prepare(grant) && store.activate(grant,decoded->boot,decoded->generation));
    if (argc == 4) {
        // Retain original WSPR frame fields while giving each standalone vector a unique occurrence.
        for (int index : {0, 1, 27})
            assert(store.receive(fixture.at("cases")[index].at("datagram").get<std::string>(),route));
        auto gap = Json::parse(fixture.at("cases")[2].at("datagram").get<std::string>());
        gap[8] = "1"; // An empty store expects the first Gap in its own sequence namespace.
        assert(store.receive(signed_data(gap,key),route));
        for (int index : {35, 43, 51, 55}) {
            auto sample = Json::parse(fixture.at("cases")[index].at("datagram").get<std::string>());
            sample[6] = packet[6];
            sample[7] = packet[7];
            sample[8] = std::to_string(index);
            char occurrence[17];
            std::snprintf(occurrence,sizeof(occurrence),"%016x",index);
            sample[9][1] = occurrence;
            if (index == 35)
                sample[9][14] = 256 + 165; // I²C selection with logical byte 0xa5.
            assert(store.receive(signed_data(sample,key),route));
        }
        wsprrypi::history::Store native(grant.pi,journal);
        wsprrypi::history::Context simulated;
        const auto generation = native.admit(simulated);
        assert(generation);
        native.started(generation);
        native.terminal(generation,{wsprrypi::history::SourceOutcome::Complete,wsprrypi::history::Cleanup::Confirmed},true);
        wsprrypi::history::ObservationServer server(native,{},[&](auto cursor){return store.observation(cursor);});
        std::cout << "ready" << std::endl;
        for (std::string command; std::cin >> command;) {
            if (command == "age") {
                elapsed.fetch_add(8*86400);
                for (unsigned turn=0; turn<16; ++turn)
                    assert(store.maintain());
            } else if (command == "publish") {
                unsigned target;
                assert(std::cin >> target && target <= 151);
                auto descriptor = Json::parse(store.observation(std::nullopt));
                auto high = std::stoul(descriptor["head_ordinal"].get<std::string>());
                while (high < target) {
                    ++high;
                    packet[8] = std::to_string(1000+high);
                    char value[17];
                    std::snprintf(value,sizeof(value),"%016lx",10000+high);
                    packet[9][1] = value;
                    assert(store.receive(signed_data(packet,key),route));
                }
            } else {
                return 2;
            }
            std::cout << command << " " << store.observation(std::nullopt) << std::endl;
        }
        return 0;
    }
    auto checkpoint = Json::parse(store.observation(std::nullopt)).at("origin").get<std::string>();
    unsigned published = 0;
    for (unsigned i = 1; i <= 2049; ++i) {
        char occurrence[17];
        std::snprintf(occurrence,sizeof(occurrence),"%016x",i);
        packet[8] = std::to_string(i);
        packet[9][1] = occurrence;
        assert(store.receive(signed_data(packet,key),route));
        auto page = Json::parse(store.observation(checkpoint));
        assert(page.at("state") == "ready");
        published += page.at("records").size();
        checkpoint = page.at("next");
    }
    assert(published == 2050); // one boot and 2,049 accepted completions
    std::cout << "2,049 signed receipts accepted with an independently advancing reader\n";
}

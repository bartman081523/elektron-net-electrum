from unittest.mock import Mock, patch

from electrum import constants
from electrum.fee_policy import (FeeHistogram, FeePolicy, FeeTimeEstimates,
                                 FEERATE_DEFAULT_RELAY, FEERATE_FALLBACK_STATIC_FEE)
from electrum.util import NoDynamicFeeEstimates

from . import ElectrumTestCase


class Test_FeeHistogram(ElectrumTestCase):

    def setUp(self):
        super(Test_FeeHistogram, self).setUp()

    def tearDown(self):
        super(Test_FeeHistogram, self).tearDown()

    def test_depth_target_to_fee(self):
        mempool_fees = FeeHistogram()
        mempool_fees.set_data([[49, 100110], [10, 121301], [6, 153731], [5, 125872], [1, 36488810]])
        self.assertEqual( 2 * 1000, mempool_fees.depth_target_to_fee(1000000))
        self.assertEqual( 6 * 1000, mempool_fees.depth_target_to_fee( 500000))
        self.assertEqual( 7 * 1000, mempool_fees.depth_target_to_fee( 250000))
        self.assertEqual(11 * 1000, mempool_fees.depth_target_to_fee( 200000))
        self.assertEqual(50 * 1000, mempool_fees.depth_target_to_fee( 100000))
        mempool_fees.set_data([])
        self.assertEqual( 1 * 1000, mempool_fees.depth_target_to_fee(10 ** 5))
        self.assertEqual( 1 * 1000, mempool_fees.depth_target_to_fee(10 ** 6))
        self.assertEqual( 1 * 1000, mempool_fees.depth_target_to_fee(10 ** 7))
        mempool_fees.set_data([[1, 36488810]])
        self.assertEqual( 2 * 1000, mempool_fees.depth_target_to_fee(10 ** 5))
        self.assertEqual( 2 * 1000, mempool_fees.depth_target_to_fee(10 ** 6))
        self.assertEqual( 2 * 1000, mempool_fees.depth_target_to_fee(10 ** 7))
        self.assertEqual( 1 * 1000, mempool_fees.depth_target_to_fee(10 ** 8))
        mempool_fees.set_data([[5, 125872], [1, 36488810]])
        self.assertEqual( 6 * 1000, mempool_fees.depth_target_to_fee(10 ** 5))
        self.assertEqual( 2 * 1000, mempool_fees.depth_target_to_fee(10 ** 6))
        self.assertEqual( 2 * 1000, mempool_fees.depth_target_to_fee(10 ** 7))
        self.assertEqual( 1 * 1000, mempool_fees.depth_target_to_fee(10 ** 8))
        mempool_fees.set_data([])
        self.assertEqual(1 * 1000, mempool_fees.depth_target_to_fee(10 ** 5))
        mempool_fees.set_data(None)
        self.assertEqual(None, mempool_fees.depth_target_to_fee(10 ** 5))

    def test_fee_to_depth(self):
        mempool_fees = FeeHistogram()
        mempool_fees.set_data([[49, 100000], [10, 120000], [6, 150000], [5, 125000], [1, 36000000]])
        self.assertEqual(100000, mempool_fees.fee_to_depth(500))
        self.assertEqual(100000, mempool_fees.fee_to_depth(50))
        self.assertEqual(100000, mempool_fees.fee_to_depth(49))
        self.assertEqual(220000, mempool_fees.fee_to_depth(48))
        self.assertEqual(220000, mempool_fees.fee_to_depth(10))
        self.assertEqual(370000, mempool_fees.fee_to_depth(9))
        self.assertEqual(370000, mempool_fees.fee_to_depth(6.5))
        self.assertEqual(370000, mempool_fees.fee_to_depth(6))
        self.assertEqual(495000, mempool_fees.fee_to_depth(5.5))
        self.assertEqual(36495000, mempool_fees.fee_to_depth(0.5))



class Test_MissingFeeEstimates(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.policy = FeePolicy("eta:2")
        self.network = Mock()
        self.network.fee_estimates = FeeTimeEstimates()

    def test_testnet_empty_estimates_use_relay_fee(self):
        with patch.object(constants, "net", constants.ElektronTestnet):
            self.assertEqual(FEERATE_DEFAULT_RELAY,
                             self.policy.estimate_fee(1000, network=self.network))

    def test_testnet_available_estimate_takes_precedence(self):
        with patch.object(constants, "net", constants.ElektronTestnet):
            self.network.fee_estimates.set_data(2, 5000)
            self.assertEqual(5000, self.policy.estimate_fee(1000, network=self.network))

    def test_testnet_partial_estimates_preserve_missing_target_error(self):
        with patch.object(constants, "net", constants.ElektronTestnet):
            self.network.fee_estimates.set_data(1008, 5000)
            with self.assertRaises(NoDynamicFeeEstimates):
                self.policy.estimate_fee(1000, network=self.network)

    def test_mainnet_missing_estimate_requires_explicit_fallback(self):
        with patch.object(constants, "net", constants.BitcoinMainnet):
            with self.assertRaises(NoDynamicFeeEstimates):
                self.policy.estimate_fee(1000, network=self.network)
            self.assertEqual(FEERATE_FALLBACK_STATIC_FEE,
                             self.policy.estimate_fee(1000, network=self.network,
                                 allow_fallback_to_static_rates=True))

    def test_legacy_bitcoin_testnet_is_not_affected(self):
        with patch.object(constants, "net", constants.BitcoinTestnet):
            with self.assertRaises(NoDynamicFeeEstimates):
                self.policy.estimate_fee(1000, network=self.network)

    def test_other_testnet_is_not_affected(self):
        with patch.object(constants, "net", constants.BitcoinTestnet4):
            with self.assertRaises(NoDynamicFeeEstimates):
                self.policy.estimate_fee(1000, network=self.network)

    def test_no_network_is_not_a_testnet_estimate_failure(self):
        with patch.object(constants, "net", constants.ElektronTestnet):
            with self.assertRaises(NoDynamicFeeEstimates):
                self.policy.estimate_fee(1000)

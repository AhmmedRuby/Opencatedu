from odoo import models, fields, api, _
from odoo.exceptions import UserError
from dateutil.relativedelta import relativedelta

class OpStudent(models.Model):
    _inherit = "op.student"

    # --- Configuration Fields ---
    fees_term_id = fields.Many2one('op.fees.terms', string='Payment Term')
    fees_start_date = fields.Date('Start Date', default=fields.Date.today)
    
    # Link to products like Bus, Library, Uniform
    service_ids = fields.Many2many('product.product', string="Added Services")
    
    # Discount Categories
    discount_type = fields.Selection([
        ('none', 'None'),
        ('sibling', 'Sibling Discount (10%)'),
        ('teacher', 'Teacher/Staff Discount (20%)'),
        ('corporate', 'Corporate Discount'),
        ('date_promo', 'Date-Based Promo')
    ], string="Discount Scheme", default='none')

    # --- Financial Dashboard Fields ---
    amount_due = fields.Monetary(compute="_compute_financials", string="Remaining Balance")
    next_payment_date = fields.Date(compute="_compute_financials", string="Next Payment Due")
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')

    @api.depends('fees_detail_ids', 'fees_detail_ids.state', 'fees_detail_ids.invoice_id.payment_state')
    def _compute_financials(self):
        for student in self:
            total_fees = sum(student.fees_detail_ids.mapped('amount'))
            paid_fees = 0.0
            for fee in student.fees_detail_ids:
                # Check if invoiced and paid
                if fee.invoice_id and fee.invoice_id.payment_state in ['paid', 'in_payment']:
                    paid_fees += fee.amount

            student.amount_due = total_fees - paid_fees

            # Get next draft payment date
            next_fee = student.fees_detail_ids.filtered(lambda r: r.state == 'draft').sorted('date')
            student.next_payment_date = next_fee[0].date if next_fee else False

    # --- Fee Generation Logic ---
    def generate_student_fees(self):
        self.ensure_one()
        fees_obj = self.env['op.student.fees.details']
        
        # 1. Validation
        if not self.fees_term_id:
            raise UserError(_("Please select a Payment Plan (Fees Term) first."))
        
        # 2. Calculate Total Base Amount
        # Assuming we take the price from the Services + A Base Tuition (e.g. 10,000)
        # Ideally, fetch base tuition from Course -> Product
        base_tuition = 10000.0  # You can replace this with self.course_id.product_id.lst_price
        
        total_amount = base_tuition
        for service in self.service_ids:
            total_amount += service.lst_price

        # 3. Calculate Discount
        discount_percent = 0.0
        if self.discount_type == 'sibling':
            discount_percent = 10.0
        elif self.discount_type == 'teacher':
            discount_percent = 20.0
        # (Add other discount logic here)

        # 4. Generate Lines based on Terms
        fees_term = self.fees_term_id
        start_date = self.fees_start_date
        lines_to_create = []

        # -- Annual --
        if fees_term.fees_terms == 'annual_system':
            lines_to_create.append({
                'amount': total_amount, 
                'date': start_date
            })

        # -- Monthly (10 Months) --
        elif fees_term.fees_terms == 'monthly_system':
            monthly_amt = total_amount / 10
            for i in range(10):
                lines_to_create.append({
                    'amount': monthly_amt, 
                    'date': start_date + relativedelta(months=i)
                })

        # -- Semester (50/50) --
        elif fees_term.fees_terms == 'semester_system_2':
            half_amt = total_amount / 2
            lines_to_create.append({'amount': half_amt, 'date': start_date})
            lines_to_create.append({'amount': half_amt, 'date': start_date + relativedelta(months=5)})

        # -- Fallback / Fixed Days --
        else:
            # If standard logic, just create 1 line or use existing module logic
            lines_to_create.append({'amount': total_amount, 'date': start_date})

        # 5. Create Records
        # Clear old draft fees first to avoid duplicates
        self.fees_detail_ids.filtered(lambda r: r.state == 'draft').unlink()
        
        product_id = self.env['product.product'].search([], limit=1).id # Default fallback product
        
        for line in lines_to_create:
            fees_obj.create({
                'student_id': self.id,
                'fees_line_id': False, # Optional if manual
                'amount': line['amount'],
                'date': line['date'],
                'product_id': product_id, # Set Tuition Product ID here
                'discount': discount_percent,
                'state': 'draft'
            })

    # --- Cancellation Logic ---
    def action_cancel_admission(self):
        """ Calculates 25% or 35% penalty based on date """
        for student in self:
            if not student.fees_start_date:
                raise UserError(_("No Fees Start Date found."))
                
            days_passed = (fields.Date.today() - student.fees_start_date).days
            penalty_pct = 0.0

            if days_passed <= 7 and days_passed >= 0:
                penalty_pct = 25.0
            elif days_passed > 7 and days_passed <= 30:
                penalty_pct = 35.0
            
            # Remove future draft payments
            student.fees_detail_ids.filtered(lambda r: r.state == 'draft').unlink()
            
            if penalty_pct > 0:
                # Create a Penalty Fee Line
                # Calculate based on Total Base Tuition (simplified)
                base_tuition = 10000.0 
                penalty_amt = base_tuition * (penalty_pct / 100)
                
                self.env['op.student.fees.details'].create({
                    'student_id': student.id,
                    'amount': penalty_amt,
                    'date': fields.Date.today(),
                    'product_id': self.env['product.product'].search([], limit=1).id,
                    'state': 'draft' # Or directly 'invoice' if you add logic
                })
                
            student.active = False